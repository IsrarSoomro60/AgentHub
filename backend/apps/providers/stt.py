"""Speech-to-text providers: OpenAI, Deepgram, AssemblyAI, Google (Gemini) and a keyless demo."""
import base64
import time

from django.conf import settings

from .base import ProviderError, STTProvider, TranscriptionResult
from .speech import base_type, short_language, validate_audio
from .transport import get_json, post_data, post_json


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _result(text, started, language="", duration=0.0, provider="") -> TranscriptionResult:
    text = (text or "").strip()
    if not text:  # silence, noise or an unusable recording: the call flow treats this as "nothing heard"
        return TranscriptionResult(text="", language=language, duration_seconds=duration, latency_ms=_ms(started))
    return TranscriptionResult(text=text, language=language, duration_seconds=duration, latency_ms=_ms(started))


class OpenAISTT(STTProvider):
    name = "openai"
    display = "OpenAI"
    url = "https://api.openai.com/v1/audio/transcriptions"

    def __init__(self, api_key=""):
        self.api_key = api_key

    def transcribe(self, audio, *, content_type, language=None, model=None):
        started = time.monotonic()
        kind, ext = validate_audio(audio, content_type)
        form = {"model": model or "whisper-1", "response_format": "json"}
        lang = short_language(language)
        if lang:
            form["language"] = lang
        data = post_data(
            self.url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            files={"file": (f"audio.{ext}", audio, kind)},
            form=form,
            provider=self.display,
            secrets=[self.api_key],
        )
        return _result(data.get("text"), started, language=lang or "")


class DeepgramSTT(STTProvider):
    name = "deepgram"
    display = "Deepgram"
    url = "https://api.deepgram.com/v1/listen"

    def __init__(self, api_key=""):
        self.api_key = api_key

    def transcribe(self, audio, *, content_type, language=None, model=None):
        started = time.monotonic()
        kind, _ = validate_audio(audio, content_type)
        params = {"model": model or "nova-3", "smart_format": "true"}
        lang = short_language(language)
        if lang:
            params["language"] = lang
        data = post_data(
            self.url,
            headers={"Authorization": f"Token {self.api_key}", "Content-Type": kind},
            data=audio,
            params=params,
            provider=self.display,
            secrets=[self.api_key],
        )
        try:
            alt = data["results"]["channels"][0]["alternatives"][0]
            text = alt.get("transcript", "")
        except (KeyError, IndexError, TypeError):
            raise ProviderError(f"{self.display} sent an unreadable answer.")
        duration = float((data.get("metadata") or {}).get("duration") or 0)
        return _result(text, started, language=lang or "", duration=duration)


class AssemblyAISTT(STTProvider):
    """AssemblyAI works in three steps: upload the audio, ask for a transcript, then wait until it is ready."""

    name = "assemblyai"
    display = "AssemblyAI"
    base = "https://api.assemblyai.com/v2"

    def __init__(self, api_key=""):
        self.api_key = api_key

    def transcribe(self, audio, *, content_type, language=None, model=None):
        started = time.monotonic()
        validate_audio(audio, content_type)
        headers = {"authorization": self.api_key}
        secrets = [self.api_key]
        upload = post_data(f"{self.base}/upload", headers={**headers, "content-type": "application/octet-stream"}, data=audio, provider=self.display, secrets=secrets)
        audio_url = upload.get("upload_url")
        if not audio_url:
            raise ProviderError(f"{self.display} sent an unreadable answer.")
        # the language is detected from the audio (short calls are usually one language)
        created = post_json(
            f"{self.base}/transcript",
            headers={**headers, "content-type": "application/json"},
            payload={"audio_url": audio_url, "language_detection": True},
            provider=self.display,
            secrets=secrets,
        )
        transcript_id = created.get("id")
        if not transcript_id:
            raise ProviderError(f"{self.display} sent an unreadable answer.")

        deadline = time.monotonic() + settings.SPEECH_POLL_TIMEOUT
        while True:
            data = get_json(f"{self.base}/transcript/{transcript_id}", headers=headers, provider=self.display, secrets=secrets)
            status = data.get("status")
            if status == "completed":
                return _result(data.get("text"), started, language=str(data.get("language_code") or ""), duration=float(data.get("audio_duration") or 0))
            if status == "error":
                raise ProviderError(f"{self.display} could not transcribe this recording.")
            if time.monotonic() > deadline:
                raise ProviderError(f"{self.display} took too long to transcribe.", retryable=True)
            time.sleep(settings.SPEECH_POLL_INTERVAL)


class GoogleSTT(STTProvider):
    """Speech-to-text using Gemini's native multimodal audio understanding (uses GOOGLE_API_KEY)."""

    name = "google"
    display = "Google (Gemini)"
    base_url = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(self, api_key=""):
        self.api_key = api_key

    def transcribe(self, audio, *, content_type, language=None, model=None):
        started = time.monotonic()
        kind, _ = validate_audio(audio, content_type)
        lang = short_language(language)
        prompt = "Transcribe the spoken words verbatim. Output only the transcript text, or an empty string if there is no speech."
        if lang:
            prompt += f" Primary language hint: {lang}."
        model_id = model or "gemini-3.5-flash"
        gen_cfg = {"temperature": 0.0}
        if "lite" not in model_id.lower():
            gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
        data = post_json(
            f"{self.base_url}/{model_id}:generateContent",
            headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
            payload={
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {"text": prompt},
                            {"inlineData": {"mimeType": kind, "data": base64.b64encode(audio).decode("ascii")}},
                        ],
                    }
                ],
                "generationConfig": gen_cfg,
            },
            provider=self.display,
            secrets=[self.api_key],
        )
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        except (KeyError, IndexError, TypeError):
            raise ProviderError(f"{self.display} sent an unreadable answer.")
        return _result(text, started, language=lang or "")


class DemoSTT(STTProvider):
    """
    Needs no key, and cannot understand audio. It only accepts plain text (content type text/plain), which is what the
    playground sends when you type instead of speak. It lets the whole call flow be tried before any key exists.
    """

    name = "demo"
    NO_AUDIO = (
        "The built-in demo cannot understand speech. Add a speech-to-text key (for example OPENAI_API_KEY) to talk to "
        "the agent, or type your message instead."
    )

    def transcribe(self, audio, *, content_type, language=None, model=None):
        started = time.monotonic()
        if base_type(content_type) != "text/plain":
            raise ProviderError(self.NO_AUDIO)
        try:
            text = audio.decode("utf-8")
        except UnicodeDecodeError:
            raise ProviderError("The text could not be read.")
        return _result(text, started, language=short_language(language) or "")
