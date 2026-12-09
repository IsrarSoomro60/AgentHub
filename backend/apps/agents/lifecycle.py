"""
Agent life cycle:  Create -> Configure -> Test -> Publish -> Embed.

    draft <-> testing -> published <-> paused        (any of them -> archived;  archived -> draft)

Every change runs under a row lock, so two people clicking Publish at once cannot race, and every change is written to
the agent's activity log.
"""
import copy

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied

from apps.conversations.models import AgentLog
from apps.core.exceptions import Conflict

from . import readiness
from .models import Agent

S = Agent.Status

ALLOWED = {
    S.DRAFT: {S.TESTING, S.PUBLISHED, S.ARCHIVED},
    S.TESTING: {S.DRAFT, S.PUBLISHED, S.ARCHIVED},
    S.PUBLISHED: {S.PAUSED, S.ARCHIVED},
    S.PAUSED: {S.PUBLISHED, S.TESTING, S.ARCHIVED},
    S.ARCHIVED: {S.DRAFT},
}

# everything that is copied when an agent is duplicated (not: status, dates, conversations, leads)
COPIED_FIELDS = (
    "description", "agent_type", "llm_provider", "model", "temperature", "max_tokens", "system_instructions",
    "personality", "tone", "language", "welcome_message", "conversation_rules", "business_information", "faqs",
    "restricted_topics", "escalation_rules", "handoff_config", "lead_config", "widget_config", "voice_config",
)  # fmt: skip


class NotReady(APIException):
    status_code = 400
    default_code = "not_ready"

    def __init__(self, result):
        super().__init__({"detail": "This agent is not ready to publish.", "errors": result.errors, "warnings": result.warnings})


def log_event(agent, event, *, user=None, level="info", **detail):
    AgentLog.objects.create(
        organization_id=agent.organization_id,
        agent=agent,
        level=level,
        event=event,
        detail={"by": str(user.pk) if user is not None else None, **detail},
    )


def change_status(agent_id, target, *, user, is_admin) -> Agent:
    """
    Move an agent to `target`. Going live or leaving live changes what real customers see, so it needs an admin.
    Asking for the status the agent already has is a harmless no-op (a double click must not fail).
    """
    try:
        with transaction.atomic():
            agent = Agent.objects.select_for_update(of=("self",)).select_related("website").get(pk=agent_id)
            current = agent.status
            if current == target:
                return agent
            if target not in ALLOWED[current]:
                hint = " Restore the agent first." if current == S.ARCHIVED else ""
                raise Conflict(f"An agent that is '{current}' cannot become '{target}'.{hint}")
            if (target == S.PUBLISHED or current == S.PUBLISHED) and not is_admin:
                raise PermissionDenied("Only an admin or owner can publish, pause or archive a live agent.")
            if target == S.PUBLISHED:
                result = readiness.evaluate(agent)
                if not result.ready:
                    raise NotReady(result)
            agent.status = target
            if target == S.PUBLISHED and agent.published_at is None:
                agent.published_at = timezone.now()
            agent.save(update_fields=["status", "published_at", "updated_at"])
            log_event(agent, "status_changed", user=user, from_status=current, to_status=target)
            return agent
    except IntegrityError:  # restoring an archived agent whose name was taken in the meantime
        raise Conflict("Another active agent of this website already uses this name. Rename one of them first.")


def duplicate_agent(source: Agent, *, user, name=None) -> Agent:
    """Copy the configuration into a new draft agent. A name that is given must be free; otherwise '(copy)' is added."""
    explicit = bool(name and name.strip())
    base = name.strip() if explicit else f"{source.name[:150]} (copy)"

    def taken(candidate):
        return Agent.objects.filter(website=source.website, name__iexact=candidate).exclude(status=S.ARCHIVED).exists()

    if explicit and taken(base):
        raise serializers.ValidationError({"name": "An agent with this name already exists for this website."})

    for attempt in range(1, 6):
        candidate = base if attempt == 1 else f"{base[:150]} {attempt}"
        if not explicit and taken(candidate):
            continue
        try:
            with transaction.atomic():
                copy_ = Agent.objects.create(
                    organization_id=source.organization_id,
                    website=source.website,
                    name=candidate,
                    status=S.DRAFT,
                    **{f: copy.deepcopy(getattr(source, f)) for f in COPIED_FIELDS},
                )
                copy_.knowledge_bases.set(source.knowledge_bases.all())
        except IntegrityError:
            if explicit:
                raise serializers.ValidationError({"name": "An agent with this name already exists for this website."})
            continue  # somebody took the name a moment ago: try the next suffix
        log_event(copy_, "created", user=user, duplicated_from=str(source.pk))
        return copy_
    raise Conflict("Could not find a free name for the copy. Give it a name.")
