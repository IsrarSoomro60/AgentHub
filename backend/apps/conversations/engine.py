"""
The chat engine: one customer message in, one answer out.

    1. safety checks (restricted topics, request for a human)  -> canned answer, no AI call
    2. retrieve the best knowledge passages (tenant-safe)
    3. build the prompt (agent settings + history + passages) and call the agent's AI provider
    4. save both messages with tokens, latency, model and the sources used
"""
import re
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction

from apps.accounts import plans
from apps.agents import defaults
from apps.core.exceptions import Conflict
from apps.knowledge import retrieval
from apps.knowledge.providers import ProviderError as EmbeddingError
from apps.providers.base import ProviderError
from apps.providers.registry import get_llm_provider

from . import handoff, leadflow, prompts
from .models import AgentLog, Conversation, Lead, Message

HUMAN_RE = re.compile(
    r"\b(human|real person|live agent|representative|operator|speak to (a |an )?(person|someone|agent)|talk to (a |an )?(person|someone|agent))\b",
    re.IGNORECASE,
)
COMPLAINT_RE = re.compile(
    r"\b(complain(?:t|ts|ing)?|unacceptable|terrible|furious|angry|disgusted|ridiculous|scam|fraud|not happy|very unhappy|"
    r"disappointed|rip[- ]?off)\b",
    re.IGNORECASE,
)
RESTRICTED_REPLY = "I'm sorry, I can't help with that topic. Is there something else I can help you with?"
SERVICE_DOWN = "The AI model could not answer right now. Please try again in a moment."


@dataclass
class Reply:
    message: Message
    sources: list = field(default_factory=list)
    handoff: bool = False
    canned: bool = False
    lead: Lead | None = None


class ChatUnavailable(Exception):
    """The AI provider (or embeddings) failed. `message` is safe to show."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _history(conversation):
    rows = list(conversation.messages.exclude(role=Message.Role.SYSTEM).exclude(content="").order_by("-created_at")[: settings.CHAT_HISTORY_MESSAGES])
    return [(m.role, m.content) for m in reversed(rows) if not m.error]


def _restricted(agent, text):
    lowered = text.lower()
    return next((t for t in agent.restricted_topics if t.lower() in lowered), None)


def _handoff_reason(agent, text):
    """Why this message should go to a person (per the agent's handoff triggers), or None."""
    cfg = agent.handoff_config or {}
    if not cfg.get("enabled"):
        return None
    triggers = cfg.get("triggers", [])
    if "customer_requests_human" in triggers and HUMAN_RE.search(text):
        return "Customer asked for a human"
    if "complaint" in triggers and COMPLAINT_RE.search(text):
        return "Customer complaint"
    return None


def _save_pair(conversation, question, answer, **assistant_fields):
    user_msg = Message.objects.create(organization_id=conversation.organization_id, conversation=conversation, role=Message.Role.USER, content=question)
    bot_msg = Message.objects.create(organization_id=conversation.organization_id, conversation=conversation, role=Message.Role.ASSISTANT, content=answer, **assistant_fields)
    return user_msg, bot_msg


def respond(agent, conversation: Conversation, question: str) -> Reply:
    question = question.strip()
    if conversation.messages.count() >= settings.CHAT_MAX_CONVERSATION_MESSAGES:
        raise Conflict("This conversation is too long. Start a new one.")
    try:
        plans.check_messages(agent.organization)
    except plans.PlanLimitReached as exc:
        _log(agent, conversation, "plan_limit_reached", level="warning", limit="messages_per_month")
        raise ChatUnavailable(exc.message)

    topic = _restricted(agent, question)
    if topic:
        with transaction.atomic():
            _, bot = _save_pair(conversation, question, RESTRICTED_REPLY, model="rule:restricted_topic")
            _log(agent, conversation, "restricted_topic", topic=topic)
        return Reply(message=bot, canned=True)

    reason = _handoff_reason(agent, question)
    if reason:
        text = (agent.handoff_config or {}).get("message") or defaults.HANDOFF_MESSAGE
        with transaction.atomic():
            _, bot = _save_pair(conversation, question, text, model="rule:handoff")
            Conversation.objects.filter(pk=conversation.pk).update(
                handoff_requested=True, handoff_reason=reason, status=Conversation.Status.HANDED_OFF
            )
            _log(agent, conversation, "handoff_requested", reason=reason)
            handoff.deliver(conversation, reason)
        conversation.refresh_from_db()
        return Reply(message=bot, handoff=True, canned=True)

    with transaction.atomic():
        step = leadflow.handle_user_message(agent, conversation, question)
        if step and step.reply:
            _, bot = _save_pair(conversation, question, step.reply, model="rule:lead")
            return Reply(message=bot, canned=True, lead=step.lead)

    kb_ids = list(agent.knowledge_bases.values_list("pk", flat=True))
    try:
        hits = retrieval.search(agent.organization, kb_ids, question, settings.CHAT_TOP_K, settings.CHAT_MIN_SCORE)
    except EmbeddingError as exc:
        _fail(agent, conversation, question, "embedding_failed", str(exc))
        raise ChatUnavailable("The knowledge search is unavailable right now. Please try again in a moment.")

    messages = prompts.build_messages(
        agent, _history(conversation), question, [h.chunk.content for h in hits], voice=conversation.channel == Conversation.Channel.VOICE
    )
    try:
        result = get_llm_provider(agent.llm_provider).complete(
            messages, model=agent.model, temperature=agent.temperature, max_tokens=agent.max_tokens
        )
    except ProviderError as exc:
        _fail(agent, conversation, question, "llm_failed", exc.message)
        raise ChatUnavailable(exc.message or SERVICE_DOWN)

    sources = [
        {"chunk_id": str(h.chunk.pk), "score": h.score, "source_id": str(h.chunk.source_id), "source_title": h.chunk.source.title, "source_url": h.chunk.source_url}
        for h in hits
    ]
    with transaction.atomic():
        extra = (step.append if step else "") or leadflow.offer_after_answer(agent, conversation, question)
        _, bot = _save_pair(
            conversation, question, f"{result.text}\n\n{extra}" if extra else result.text,
            model=result.model, prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
            latency_ms=result.latency_ms, sources=sources,
        )  # fmt: skip
        _log(agent, conversation, "answered", tokens=result.prompt_tokens + result.completion_tokens, latency_ms=result.latency_ms, sources=len(sources))
    return Reply(message=bot, sources=sources)


def _log(agent, conversation, event, level="info", **detail):
    AgentLog.objects.create(organization_id=agent.organization_id, agent=agent, conversation=conversation, level=level, event=event, detail=detail)


def _fail(agent, conversation, question, event, message):
    """Keep what the customer asked and why it failed, so the playground can show it and a retry has the history."""
    with transaction.atomic():
        Message.objects.create(organization_id=conversation.organization_id, conversation=conversation, role=Message.Role.USER, content=question, error=message)
        _log(agent, conversation, event, level="error", message=message)
