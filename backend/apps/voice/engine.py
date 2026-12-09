"""
The call engine: everything that happens during one phone-style conversation with a voice agent.

    start_call   greeting (or the "we are closed" message when outside business hours)  ->  spoken audio
    handle_turn  caller audio (or typed text)  ->  speech-to-text  ->  the chat engine  ->  text-to-speech
    end_call     saves how long the call lasted and how it ended

A call is a `Conversation` with channel "voice". Audio itself is not stored, only the words, so the transcript, token
use, response times and agent log work exactly like the chat ones. The engine is turn based: the browser (or a phone
bridge later) sends one recording per turn and plays the answer; nothing here needs a long-lived connection.

Rules applied here, all taken from the agent's `voice_config`:
    call_behavior.max_duration_seconds   the call ends politely when it has run this long
    call_behavior.silence_timeout_seconds  how long the client waits for speech before sending an empty turn
    business_hours.mode / outside_hours_message
    transfer.enabled / transfer.phone    "let me talk to a person" ends the call and hands back the number
    fallback_message                     spoken when nothing was heard or a provider failed
"""
import re
import time
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.agents import defaults
from apps.agents.models import Agent
from apps.accounts import plans
from apps.conversations import engine as chat
from apps.conversations import handoff
from apps.conversations.models import AgentLog, Conversation, Message
from apps.core.exceptions import Conflict
from apps.providers.base import ProviderError, SpeechResult
from apps.providers.registry import get_stt_provider, get_tts_provider
from apps.providers.speech import MAX_TTS_CHARS

from . import hours

MAX_NO_INPUT = 3  # empty turns in a row before the agent hangs up
MAX_ERRORS = 3  # provider failures in a row before the agent hangs up



class CallUnavailable(Exception):
    """The call could not start. `message` is safe to show."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


@dataclass
class CallResult:
    conversation: Conversation
    text: str  # what the agent says
    audio: SpeechResult | None = None  # None when speech could not be produced (see `error`)
    user_text: str = ""  # what the caller said, as understood
    ended: bool = False
    outcome: str = ""
    handoff: bool = False
    transfer_phone: str = ""
    fallback: bool = False
    error: str = ""
    sources: list = field(default_factory=list)
    timings: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- small helpers
def _ms(started):
    return int((time.monotonic() - started) * 1000)


def speakable(text: str) -> str:
    """Text as it should be said: no markdown, links or bullet signs, and short enough for the speech provider."""
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text or "")
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"^\s*[-•*]\s+", "", cleaned, flags=re.M)
    cleaned = re.sub(r"[*_`#>]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return (cleaned or (text or "").strip())[:MAX_TTS_CHARS]


def _log(agent, conversation, event, level="info", **detail):
    AgentLog.objects.create(organization_id=agent.organization_id, agent=agent, conversation=conversation, level=level, event=event, detail=detail)


def _speak(agent, text):
    """Turn text into audio with the agent's voice. Raises ProviderError."""
    voice = agent.voice_config or {}
    return get_tts_provider(voice.get("tts_provider", "")).synthesize(
        speakable(text), voice=voice.get("tts_voice", ""), model=voice.get("tts_model") or None, speed=voice.get("speed", 1.0)
    )


def _try_speak(agent, conversation, text):
    """Like _speak, but a failure becomes (None, message) so the call can still answer in text."""
    try:
        return _speak(agent, text), ""
    except ProviderError as exc:
        _log(agent, conversation, "tts_failed", level="error", message=exc.message)
        return None, exc.message


def _counter(conversation, key, *, reset=False):
    """Count something on the call under a row lock, so two quick turns cannot lose an update."""
    with transaction.atomic():
        locked = Conversation.objects.select_for_update().get(pk=conversation.pk)
        meta = dict(locked.metadata or {})
        meta[key] = 0 if reset else int(meta.get(key, 0)) + 1
        locked.metadata = meta
        locked.save(update_fields=["metadata", "updated_at"])
    conversation.metadata = meta
    return meta[key]


def _say(conversation, text, model):
    return Message.objects.create(
        organization_id=conversation.organization_id, conversation=conversation, role=Message.Role.ASSISTANT, content=text, model=model
    )


def elapsed(conversation, now=None):
    return ((now or timezone.now()) - conversation.started_at).total_seconds()


# --------------------------------------------------------------------------- end of call
def end_call(conversation: Conversation, outcome="completed", now=None) -> Conversation:
    """Close the call and record its length. Safe to call twice: the first outcome is kept."""
    with transaction.atomic():
        locked = Conversation.objects.select_for_update().select_related("agent").get(pk=conversation.pk)
        if locked.ended_at:
            return locked
        now = now or timezone.now()
        locked.ended_at = now
        locked.duration_seconds = max(0, int((now - locked.started_at).total_seconds()))
        locked.outcome = outcome
        if locked.status == Conversation.Status.ACTIVE:
            locked.status = Conversation.Status.ENDED
        locked.save(update_fields=["ended_at", "duration_seconds", "outcome", "status", "updated_at"])
        _log(locked.agent, locked, "call_ended", outcome=outcome, duration_seconds=locked.duration_seconds)
    return locked


def close_stale_calls(organization_id=None, now=None, limit=200) -> int:
    """
    Hang up calls nobody is on any more (tab closed, connection lost). A live call touches its record on every turn,
    so a call untouched for VOICE_STALE_CALL_SECONDS is over. It is closed as 'abandoned' at its last activity.
    """
    now = now or timezone.now()
    stale = Conversation.objects.filter(
        channel=Conversation.Channel.VOICE, ended_at__isnull=True, updated_at__lt=now - timedelta(seconds=settings.VOICE_STALE_CALL_SECONDS)
    )  # fmt: skip
    if organization_id:
        stale = stale.filter(organization_id=organization_id)
    closed = 0
    for conversation in stale.select_related("agent")[:limit]:
        end_call(conversation, "abandoned", now=conversation.updated_at)
        closed += 1
    return closed


def _goodbye(agent, conversation, text, outcome, *, user_text="", timings=None, error=""):
    """Say a closing line and hang up."""
    _say(conversation, text, f"rule:{outcome}")
    audio, speech_error = _try_speak(agent, conversation, text)
    conversation = end_call(conversation, outcome)
    return CallResult(
        conversation=conversation, text=text, audio=audio, user_text=user_text, ended=True, outcome=outcome,
        error=error or speech_error, timings=timings or {},
    )  # fmt: skip


# --------------------------------------------------------------------------- start
def start_call(agent: Agent, *, caller_id="", caller_name="", respect_hours=True, now=None) -> CallResult:
    if agent.agent_type == Agent.AgentType.CHATBOT:
        raise Conflict("This agent is a chatbot and cannot take calls. Create a voice or conversational agent.")
    if agent.status == Agent.Status.ARCHIVED:
        raise Conflict("This agent is archived. Restore it to test it.")

    try:
        plans.check_voice(agent.organization)
    except plans.PlanLimitReached as exc:
        raise CallUnavailable(exc.message)

    close_stale_calls(agent.organization_id)  # tidy up this organization's abandoned calls (always against the real clock)

    voice = agent.voice_config or {}
    closed = (
        respect_hours
        and (voice.get("business_hours") or {}).get("mode") == "website_hours"
        and not hours.is_open(agent.website, now)
    )
    if closed:
        text = (voice.get("business_hours") or {}).get("outside_hours_message") or defaults.OUTSIDE_HOURS
        model = "rule:outside_hours"
    else:
        text = voice.get("greeting") or defaults.default_greeting(agent.website.company_name or agent.website.name)
        model = "rule:greeting"

    with transaction.atomic():
        conversation = Conversation.objects.create(
            organization_id=agent.organization_id, agent=agent, channel=Conversation.Channel.VOICE,
            visitor_id=str(caller_id), visitor_name=caller_name, metadata={"no_input": 0, "errors": 0},
        )  # fmt: skip
        _say(conversation, text, model)
        _log(agent, conversation, "call_started", closed=bool(closed))

    started = time.monotonic()
    try:
        audio = _speak(agent, text)
    except ProviderError as exc:
        _log(agent, conversation, "tts_failed", level="error", message=exc.message)
        end_call(conversation, "failed")
        raise CallUnavailable(exc.message)

    timings = {"tts_ms": _ms(started)}
    if closed:
        return CallResult(conversation=end_call(conversation, "outside_hours"), text=text, audio=audio, ended=True, outcome="outside_hours", timings=timings)
    return CallResult(conversation=conversation, text=text, audio=audio, timings=timings)


# --------------------------------------------------------------------------- one turn
def _transfer(agent, conversation, user_text, voice, timings):
    phone = (voice.get("transfer") or {}).get("phone", "")
    with transaction.atomic():
        chat._save_pair(conversation, user_text, defaults.TRANSFER_MESSAGE, model="rule:transfer")
        Conversation.objects.filter(pk=conversation.pk).update(
            handoff_requested=True, handoff_reason="Caller asked for a person (call transferred)", status=Conversation.Status.HANDED_OFF
        )
        _log(agent, conversation, "call_transferred", phone=phone)
        handoff.deliver(conversation, "Caller asked for a person (call transferred)")
    audio, error = _try_speak(agent, conversation, defaults.TRANSFER_MESSAGE)
    conversation = end_call(conversation, "transferred")
    return CallResult(
        conversation=conversation, text=defaults.TRANSFER_MESSAGE, audio=audio, user_text=user_text, ended=True, outcome="transferred",
        handoff=True, transfer_phone=phone, error=error, timings=timings,
    )  # fmt: skip


def _fallback(agent, conversation, voice, *, event, message="", counter, limit, goodbye, outcome, user_text="", timings=None):
    """Something went wrong or nothing was heard: say the fallback line, or hang up after too many in a row."""
    _log(agent, conversation, event, level="warning" if counter == "no_input" else "error", message=message)
    count = _counter(conversation, counter)
    if count >= limit:
        return _goodbye(agent, conversation, goodbye, outcome, user_text=user_text, timings=timings, error=message)
    text = voice.get("fallback_message") or defaults.FALLBACK
    audio, speech_error = _try_speak(agent, conversation, text)
    return CallResult(
        conversation=conversation, text=text, audio=audio, user_text=user_text, fallback=True, error=message or speech_error, timings=timings or {}
    )  # fmt: skip


def handle_turn(agent: Agent, conversation: Conversation, *, audio: bytes | None = None, content_type: str = "", text: str | None = None, now=None) -> CallResult:
    """
    One exchange. Send either `audio` (with its content type) or typed `text`. Sending neither means "the caller said
    nothing" (the client waited `silence_timeout_seconds`); the agent asks again and hangs up after a few of these.
    """
    conversation.refresh_from_db()  # the caller may hold an old copy; the database knows if the call has ended
    if conversation.agent_id != agent.pk or conversation.channel != Conversation.Channel.VOICE:
        raise Conflict("This is not a call with this agent.")
    if conversation.ended_at:
        raise Conflict("This call has ended. Start a new call.")

    voice = agent.voice_config or {}
    timings = {}
    limit = (voice.get("call_behavior") or {}).get("max_duration_seconds", 600)
    if elapsed(conversation, now) >= limit:
        return _goodbye(agent, conversation, defaults.GOODBYE_TIME_LIMIT, "time_limit")

    # 1. what did the caller say?
    typed = (text or "").strip()
    user_text = typed
    if not typed and audio:
        started = time.monotonic()
        try:
            transcript = get_stt_provider(voice.get("stt_provider", "")).transcribe(
                audio, content_type=content_type, language=agent.language, model=voice.get("stt_model") or None
            )
        except ProviderError as exc:
            timings["stt_ms"] = _ms(started)
            return _fallback(
                agent, conversation, voice, event="stt_failed", message=exc.message, counter="errors", limit=MAX_ERRORS,
                goodbye=defaults.GOODBYE_ERROR, outcome="error", timings=timings,
            )  # fmt: skip
        timings["stt_ms"] = _ms(started)
        user_text = transcript.text.strip()
    if not user_text:
        return _fallback(
            agent, conversation, voice, event="no_input", counter="no_input", limit=MAX_NO_INPUT,
            goodbye=defaults.GOODBYE_NO_INPUT, outcome="no_response", timings=timings,
        )  # fmt: skip
    user_text = user_text[: settings.CHAT_MAX_MESSAGE_CHARS]
    _counter(conversation, "no_input", reset=True)

    # 2. a person was asked for and a transfer number is set up
    if (voice.get("transfer") or {}).get("enabled") and chat.HUMAN_RE.search(user_text):
        return _transfer(agent, conversation, user_text, voice, timings)

    # 3. the answer
    started = time.monotonic()
    try:
        reply = chat.respond(agent, conversation, user_text)
    except Conflict:
        return _goodbye(agent, conversation, defaults.GOODBYE, "too_long", user_text=user_text, timings=timings)
    except chat.ChatUnavailable as exc:
        timings["ai_ms"] = _ms(started)
        return _fallback(
            agent, conversation, voice, event="ai_failed", message=exc.message, counter="errors", limit=MAX_ERRORS,
            goodbye=defaults.GOODBYE_ERROR, outcome="error", user_text=user_text, timings=timings,
        )  # fmt: skip
    timings["ai_ms"] = _ms(started)

    # 4. say it
    started = time.monotonic()
    speech, speech_error = _try_speak(agent, conversation, reply.message.content)
    timings["tts_ms"] = _ms(started)
    timings["total_ms"] = sum(v for k, v in timings.items() if k.endswith("_ms"))

    if speech_error:
        if _counter(conversation, "errors") >= MAX_ERRORS:
            end_call(conversation, "error")
    else:
        _counter(conversation, "errors", reset=True)
    _log(
        agent, conversation, "call_turn", source="typed" if typed else "speech", handoff=reply.handoff,
        tokens=reply.message.prompt_tokens + reply.message.completion_tokens, **timings,
    )  # fmt: skip

    result = CallResult(
        conversation=conversation, text=reply.message.content, audio=speech, user_text=user_text, handoff=reply.handoff,
        error=speech_error, sources=reply.sources, timings=timings,
    )  # fmt: skip
    if reply.handoff:  # the chat rules decided a person should take over, which on a call means the call ends
        result.transfer_phone = (voice.get("transfer") or {}).get("phone", "") if (voice.get("transfer") or {}).get("enabled") else ""
        conversation = end_call(conversation, "handoff")
    else:
        conversation.refresh_from_db()
    result.conversation = conversation
    result.ended = bool(conversation.ended_at)
    result.outcome = conversation.outcome
    return result
