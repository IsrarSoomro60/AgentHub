"""
Provider-agnostic interfaces for the three AI building blocks of the platform:

    LLM  (text in -> text out)        STT  (audio in -> text out)        TTS  (text in -> audio out)

The rest of the application only talks to these interfaces. A provider is added by writing one class and listing it in
`catalog.py` / `registry.py`; nothing else has to change.
"""
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

# Knowledge passages are handed to the model inside this block. The chat engine (Phase 6) builds it with
# `format_context`, and the built-in demo model reads it back with `extract_passages`.
CONTEXT_OPEN = "<context>"
CONTEXT_CLOSE = "</context>"
CONTEXT_SEPARATOR = "\n---\n"

# Model ids end up inside URLs (Google) and request bodies, so only plain characters are accepted.
MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,99}$")
ROLES = {"system", "user", "assistant"}


class ProviderError(Exception):
    """
    An AI provider call failed. `message` is safe to show to the person using the dashboard: it never contains
    API keys or raw provider output. `detail` keeps the (redacted) provider text for logs and for retry decisions.
    """

    def __init__(self, message, *, status_code=None, retryable=False, detail=""):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        self.detail = detail


class ProviderNotConfigured(ProviderError):
    """The provider exists but the server has no API key / address for it."""


@dataclass(frozen=True)
class ChatMessage:
    role: str  # system | user | assistant
    content: str


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    finish_reason: str = ""


@dataclass
class TranscriptionResult:
    text: str
    language: str = ""
    duration_seconds: float = 0.0
    latency_ms: int = 0


@dataclass
class SpeechResult:
    audio: bytes
    content_type: str
    latency_ms: int = 0


def validate_messages(messages):
    """Shared sanity check so every provider fails the same way on bad input."""
    if not messages:
        raise ProviderError("There is nothing to send to the AI model.")
    for m in messages:
        if m.role not in ROLES or not isinstance(m.content, str):
            raise ProviderError("The conversation contains an invalid message.")
    if not any(m.role == "user" and m.content.strip() for m in messages):
        raise ProviderError("The conversation needs at least one user message.")


def format_context(passages) -> str:
    return f"{CONTEXT_OPEN}\n{CONTEXT_SEPARATOR.join(p.strip() for p in passages if p.strip())}\n{CONTEXT_CLOSE}"


def extract_passages(messages) -> list[str]:
    """Return the knowledge passages found in the most recent context block, best match first."""
    for m in reversed(messages):
        start = m.content.rfind(CONTEXT_OPEN)
        if start == -1:
            continue
        end = m.content.find(CONTEXT_CLOSE, start)
        if end == -1:
            continue
        block = m.content[start + len(CONTEXT_OPEN) : end]
        return [p.strip() for p in block.split(CONTEXT_SEPARATOR) if p.strip()]
    return []


class LLMProvider(ABC):
    name: str

    @abstractmethod
    def complete(
        self, messages: list[ChatMessage], *, model: str, temperature: float = 0.3, max_tokens: int = 600, timeout=None
    ) -> LLMResult:
        """Return the model's reply to the conversation. Raises ProviderError on any failure."""


class STTProvider(ABC):
    name: str

    @abstractmethod
    def transcribe(self, audio: bytes, *, content_type: str, language: str | None = None, model: str | None = None) -> TranscriptionResult:
        ...


class TTSProvider(ABC):
    name: str

    @abstractmethod
    def synthesize(self, text: str, *, voice: str, model: str | None = None, speed: float = 1.0) -> SpeechResult:
        ...
