"""
How a conversation ends, and how its outcome is decided.

    end_conversation        the visitor pressed "End chat", or the conversation went quiet
    close_stale_conversations   closes chats nobody has written in for a long time
    auto_outcome            resolved / lead_captured / handoff / abandoned, from what actually happened

Voice calls end through `apps.voice.engine.end_call`, which sets its own outcomes (transferred, no_response ...).
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Max
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import AgentLog, Conversation, Message

CHAT_OUTCOMES = ("resolved", "lead_captured", "handoff", "abandoned", "unresolved")
VOICE_OUTCOMES = ("completed", "outside_hours", "no_response", "time_limit", "transferred", "too_long", "error", "failed")
ALL_OUTCOMES = tuple(dict.fromkeys(CHAT_OUTCOMES + VOICE_OUTCOMES))
TEXT_CHANNELS = (Conversation.Channel.WIDGET, Conversation.Channel.PLAYGROUND, Conversation.Channel.API)


def auto_outcome(conversation: Conversation) -> str:
    """A lead beats a handoff; both beat a plain answered chat; a chat nobody answered or nobody started is abandoned."""
    if conversation.leads.exists():
        return "lead_captured"
    if conversation.handoff_requested:
        return "handoff"
    answered = conversation.messages.filter(role=Message.Role.ASSISTANT, error="")
    asked = conversation.messages.filter(role=Message.Role.USER, error="")
    return "resolved" if answered.exists() and asked.exists() else "abandoned"


def end_conversation(conversation: Conversation, *, outcome: str | None = None, now=None) -> Conversation:
    """Close it and record its length. Safe to repeat: the first end wins. A manual or earlier outcome is kept."""
    with transaction.atomic():
        locked = Conversation.objects.select_for_update().get(pk=conversation.pk)
        if locked.ended_at:
            return locked
        now = now or timezone.now()
        locked.ended_at = now
        locked.duration_seconds = max(0, int((now - locked.started_at).total_seconds()))
        if locked.status == Conversation.Status.ACTIVE:
            locked.status = Conversation.Status.ENDED
        if not locked.outcome:
            locked.outcome = outcome or auto_outcome(locked)
        locked.save(update_fields=["ended_at", "duration_seconds", "status", "outcome", "updated_at"])
        AgentLog.objects.create(
            organization_id=locked.organization_id, agent_id=locked.agent_id, conversation=locked, event="conversation_ended",
            detail={"outcome": locked.outcome, "duration_seconds": locked.duration_seconds},
        )  # fmt: skip
    return locked


def close_stale_conversations(organization_id=None, now=None, limit=200) -> int:
    """Close text chats nobody has written in for CHAT_STALE_CONVERSATION_SECONDS, ending them at their last message."""
    now = now or timezone.now()
    cutoff = now - timedelta(seconds=settings.CHAT_STALE_CONVERSATION_SECONDS)
    stale = (
        Conversation.objects.filter(channel__in=TEXT_CHANNELS, ended_at__isnull=True)
        .annotate(last_activity=Coalesce(Max("messages__created_at"), F("started_at")))
        .filter(last_activity__lt=cutoff)
    )
    if organization_id:
        stale = stale.filter(organization_id=organization_id)
    closed = 0
    for conversation in stale[:limit]:
        end_conversation(conversation, now=conversation.last_activity)
        closed += 1
    return closed
