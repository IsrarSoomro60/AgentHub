"""Shared checks for audio and text that go to speech providers, so every provider fails the same way."""
import re

from django.conf import settings

from .base import ProviderError

# the formats browsers record in (webm/ogg/mp4) and the common upload formats; the "codecs=" part is ignored
AUDIO_EXTENSIONS = {
    "audio/webm": "webm", "video/webm": "webm", "audio/ogg": "ogg", "application/ogg": "ogg",
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav", "audio/mpeg": "mp3", "audio/mp3": "mp3",
    "audio/mp4": "mp4", "audio/x-m4a": "m4a", "audio/m4a": "m4a", "audio/aac": "aac", "audio/flac": "flac",
    "audio/x-flac": "flac",
}  # fmt: skip
MIN_AUDIO_BYTES = 100  # anything smaller cannot hold speech
MAX_TTS_CHARS = 4000
LANG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
VOICE_LOCALE_RE = re.compile(r"^([a-z]{2,3}-[A-Z]{2,4})-[A-Za-z0-9_.\-]+$")  # en-US-JennyNeural, en-US-Neural2-F


def base_type(content_type: str) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def validate_audio(audio: bytes, content_type: str) -> tuple[str, str]:
    """Return (content type without parameters, file extension) or raise a message that is safe to show."""
    kind = base_type(content_type)
    if kind not in AUDIO_EXTENSIONS:
        raise ProviderError("This audio format is not supported. Use webm, ogg, wav, mp3, mp4/m4a or flac.")
    if not audio or len(audio) < MIN_AUDIO_BYTES:
        raise ProviderError("No speech was recorded. Please try again.")
    if len(audio) > settings.SPEECH_MAX_AUDIO_BYTES:
        raise ProviderError(f"The recording is too large (the limit is {settings.SPEECH_MAX_AUDIO_BYTES // (1024 * 1024)} MB).")
    return kind, AUDIO_EXTENSIONS[kind]


def short_language(language) -> str | None:
    """'en-US' -> 'en'. None when no valid language was given."""
    if not language or not LANG_RE.match(language):
        return None
    return language.split("-")[0].lower()


def validate_text(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise ProviderError("There is no text to turn into speech.")
    if len(text) > MAX_TTS_CHARS:
        raise ProviderError(f"The text is too long to speak (the limit is {MAX_TTS_CHARS} characters).")
    return text


def voice_locale(voice: str, provider: str) -> str:
    """The language part of a voice name such as 'en-US-JennyNeural'. Azure and Google need it with every request."""
    m = VOICE_LOCALE_RE.match(voice or "")
    if not m:
        raise ProviderError(f"Choose a {provider} voice such as 'en-US-JennyNeural' (language, region, name).")
    return m.group(1)
