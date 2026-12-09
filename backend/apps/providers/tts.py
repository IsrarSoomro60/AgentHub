"""Text-to-speech providers: OpenAI, ElevenLabs, Azure, Google Cloud and a keyless demo."""
import base64
import binascii
import io
import math
import re
import struct
import time
import wave
from xml.sax.saxutils import escape, quoteattr

from django.conf import settings

from .base import ProviderError, SpeechResult, TTSProvider
from .speech import validate_text, voice_locale
from .transport import post_data, post_json, post_json_for_bytes


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _audio(resp, provider, fallback_type="audio/mpeg") -> tuple[bytes, str]:
    audio = resp.content
    if not audio:
        raise ProviderError(f"{provider} sent no audio.")
    kind = (resp.headers.get("Content-Type") or fallback_type).split(";")[0].strip().lower()
    return audio, kind if kind.startswith("audio/") else fallback_type


class OpenAITTS(TTSProvider):
    name = "openai"
    display = "OpenAI"
    url = "https://api.openai.com/v1/audio/speech"

    def __init__(self, api_key=""):
        self.api_key = api_key

    def synthesize(self, text, *, voice, model=None, speed=1.0):
        started = time.monotonic()
        text = validate_text(text)
        model = model or "tts-1"
        body = {"model": model, "input": text, "voice": voice or "alloy", "response_format": "mp3"}
        # gpt-4o-mini-tts ignores speed (and some accounts reject it), so it is only sent where it is supported
        if abs(speed - 1.0) > 0.01 and not model.startswith("gpt-4o-mini-tts"):
            body["speed"] = round(speed, 2)
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            resp = post_json_for_bytes(self.url, headers=headers, payload=body, provider=self.display, secrets=[self.api_key])
        except ProviderError as exc:
            if exc.status_code == 400 and "speed" in exc.detail.lower() and "speed" in body:
                retry = {k: v for k, v in body.items() if k != "speed"}
                resp = post_json_for_bytes(self.url, headers=headers, payload=retry, provider=self.display, secrets=[self.api_key])
            else:
                raise
        audio, kind = _audio(resp, self.display)
        return SpeechResult(audio=audio, content_type=kind, latency_ms=_ms(started))


class ElevenLabsTTS(TTSProvider):
    name = "elevenlabs"
    display = "ElevenLabs"
    base = "https://api.elevenlabs.io/v1/text-to-speech"
    VOICE_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")

    def __init__(self, api_key=""):
        self.api_key = api_key

    def synthesize(self, text, *, voice, model=None, speed=1.0):
        started = time.monotonic()
        text = validate_text(text)
        if not self.VOICE_ID_RE.match(voice or ""):
            raise ProviderError("Choose an ElevenLabs voice: paste its voice id from your ElevenLabs voice library.")
        body = {"text": text, "model_id": model or "eleven_multilingual_v2"}
        if abs(speed - 1.0) > 0.01:
            body["voice_settings"] = {"speed": round(min(max(speed, 0.7), 1.2), 2)}  # ElevenLabs only allows 0.7 to 1.2
        headers = {"xi-api-key": self.api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"}
        url = f"{self.base}/{voice}?output_format=mp3_44100_128"
        try:
            resp = post_json_for_bytes(url, headers=headers, payload=body, provider=self.display, secrets=[self.api_key])
        except ProviderError as exc:
            if exc.status_code == 404:
                raise ProviderError("ElevenLabs could not find that voice or model. Check the voice id and model name.", status_code=404, detail=exc.detail)
            if exc.status_code in (400, 422) and "voice_settings" in body and ("speed" in exc.detail.lower() or "voice_settings" in exc.detail.lower()):
                retry = {k: v for k, v in body.items() if k != "voice_settings"}
                resp = post_json_for_bytes(url, headers=headers, payload=retry, provider=self.display, secrets=[self.api_key])
            else:
                raise
        audio, kind = _audio(resp, self.display)
        return SpeechResult(audio=audio, content_type=kind, latency_ms=_ms(started))


class AzureTTS(TTSProvider):
    name = "azure"
    display = "Microsoft Azure"
    REGION_RE = re.compile(r"^[a-z0-9\-]{3,30}$")

    def __init__(self, api_key="", region=""):
        self.api_key = api_key
        self.region = region

    def synthesize(self, text, *, voice, model=None, speed=1.0):
        started = time.monotonic()
        text = validate_text(text)
        if not self.REGION_RE.match(self.region or ""):
            raise ProviderError("The Azure speech region is not set correctly on the server (AZURE_SPEECH_REGION).")
        locale = voice_locale(voice, "Azure")
        rate = f"{round((speed - 1.0) * 100):+d}%"
        ssml = (
            f"<speak version='1.0' xml:lang={quoteattr(locale)} xmlns='http://www.w3.org/2001/10/synthesis'>"
            f"<voice name={quoteattr(voice)}><prosody rate={quoteattr(rate)}>{escape(text)}</prosody></voice></speak>"
        )
        resp = post_data(
            f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1",
            headers={
                "Ocp-Apim-Subscription-Key": self.api_key,
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                "User-Agent": "ai-platform",
            },
            data=ssml.encode("utf-8"),
            provider=self.display,
            secrets=[self.api_key],
            expect="response",
        )
        audio, kind = _audio(resp, self.display)
        return SpeechResult(audio=audio, content_type=kind, latency_ms=_ms(started))


class GoogleTTS(TTSProvider):
    """
    Google TTS: uses Gemini native audio generation (`gemini-2.5-flash-preview-tts`, works with a Google AI Studio
    GOOGLE_API_KEY) for Gemini voices like Kore/Puck/Aoede, and keeps Google Cloud TTS for Cloud voice IDs (e.g.
    en-US-Neural2-F).
    """

    name = "google"
    display = "Google"
    url = "https://texttospeech.googleapis.com/v1/text:synthesize"
    gemini_base = "https://generativelanguage.googleapis.com/v1beta/models"
    CLOUD_VOICE_RE = re.compile(r"^[a-z]{2,3}-[A-Z]{2}-")
    GEMINI_VOICES = frozenset({
        "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede",
        "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba",
        "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
        "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
        "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
    })

    def __init__(self, api_key=""):
        self.api_key = api_key

    def _synthesize_cloud(self, text: str, voice: str, speed: float, started: float) -> SpeechResult:
        locale = voice_locale(voice, "Google")
        data = post_json(
            self.url,
            headers={"X-Goog-Api-Key": self.api_key, "Content-Type": "application/json"},
            payload={
                "input": {"text": text},
                "voice": {"languageCode": locale, "name": voice},
                "audioConfig": {"audioEncoding": "MP3", "speakingRate": round(min(max(speed, 0.25), 4.0), 2)},
            },
            provider="Google Cloud",
            secrets=[self.api_key],
        )
        try:
            audio = base64.b64decode(data["audioContent"], validate=True)
        except (KeyError, TypeError, binascii.Error):
            raise ProviderError("Google Cloud sent an unreadable answer.")
        if not audio:
            raise ProviderError("Google Cloud sent no audio.")
        return SpeechResult(audio=audio, content_type="audio/mpeg", latency_ms=_ms(started))

    def synthesize(self, text, *, voice, model=None, speed=1.0):
        started = time.monotonic()
        text = validate_text(text)
        voice_name = (voice or "Kore").strip()
        if self.CLOUD_VOICE_RE.match(voice_name):
            return self._synthesize_cloud(text, voice_name, speed, started)
        if voice_name not in self.GEMINI_VOICES:
            raise ProviderError("Choose a Google voice (for example Kore, Puck, Aoede, or en-US-Neural2-F).")

        model_id = model or "gemini-2.5-flash-preview-tts"
        data = post_json(
            f"{self.gemini_base}/{model_id}:generateContent",
            headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
            payload={
                "contents": [{"role": "user", "parts": [{"text": f"Read the following aloud verbatim:\n{text}"}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}},
                    },
                },
            },
            provider="Google (Gemini)",
            secrets=[self.api_key],
        )
        try:
            parts = data["candidates"][0]["content"]["parts"]
            inline = next((p["inlineData"] for p in parts if isinstance(p, dict) and "inlineData" in p), None)
            if not inline or not inline.get("data"):
                raise KeyError("inlineData")
            raw = base64.b64decode(inline["data"], validate=True)
            mime = str(inline.get("mimeType") or "audio/L16;rate=24000").lower()
        except (KeyError, IndexError, TypeError, binascii.Error):
            raise ProviderError("Google (Gemini) sent an unreadable answer.")
        if not raw:
            raise ProviderError("Google (Gemini) sent no audio.")

        # Gemini TTS returns raw 16-bit PCM (audio/L16;codec=pcm;rate=24000); wrap it in a standard WAV header for browsers.
        if "l16" in mime or "pcm" in mime:
            rate_match = re.search(r"rate=(\d+)", mime)
            rate = int(rate_match.group(1)) if rate_match else 24000
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(rate)
                wav.writeframes(raw)
            return SpeechResult(audio=buf.getvalue(), content_type="audio/wav", latency_ms=_ms(started))

        content_type = mime.split(";")[0].strip()
        return SpeechResult(audio=raw, content_type=content_type if content_type.startswith("audio/") else "audio/wav", latency_ms=_ms(started))


class DemoTTS(TTSProvider):
    """
    Needs no key and does not speak words: it makes a short run of soft beeps, one per word, as a WAV file. It proves
    that the audio path works end to end; a real provider is needed for a real voice.
    """

    name = "demo"
    RATE = 16000

    def synthesize(self, text, *, voice="", model=None, speed=1.0):
        started = time.monotonic()
        words = validate_text(text).split()[:40]
        speed = min(max(speed, 0.5), 2.0)
        samples = bytearray()
        for i, word in enumerate(words):
            freq = 330 + (sum(map(ord, word)) % 5) * 55  # same word, same pitch
            length = int(self.RATE * min(0.05 + 0.012 * len(word), 0.2) / speed)
            for n in range(length):
                fade = min(1.0, n / 200, (length - n) / 200)
                samples += struct.pack("<h", int(3500 * fade * math.sin(2 * math.pi * freq * n / self.RATE)))
            samples += b"\x00\x00" * int(self.RATE * 0.04 / speed)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(self.RATE)
            wav.writeframes(bytes(samples))
        return SpeechResult(audio=buffer.getvalue(), content_type="audio/wav", latency_ms=_ms(started))
