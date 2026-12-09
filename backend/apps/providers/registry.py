"""Turn a provider name stored on an agent into a ready-to-use provider object."""
from django.conf import settings

from . import catalog
from .base import LLMProvider, ProviderError, ProviderNotConfigured, STTProvider, TTSProvider
from .llm import AnthropicChat, DemoLLM, GoogleChat, LocalChat, OpenAIChat
from .stt import AssemblyAISTT, DeepgramSTT, DemoSTT, GoogleSTT, OpenAISTT
from .tts import AzureTTS, DemoTTS, ElevenLabsTTS, GoogleTTS, OpenAITTS

LLM_CLASSES = {
    "openai": lambda: OpenAIChat(api_key=settings.AI_PROVIDERS["openai"]["api_key"]),
    "anthropic": lambda: AnthropicChat(api_key=settings.AI_PROVIDERS["anthropic"]["api_key"]),
    "google": lambda: GoogleChat(api_key=settings.AI_PROVIDERS["google"]["api_key"]),
    "local": lambda: LocalChat(api_key=settings.LOCAL_LLM_API_KEY),
    "demo": DemoLLM,
}
STT_CLASSES = {
    "openai": lambda: OpenAISTT(api_key=settings.AI_PROVIDERS["openai"]["api_key"]),
    "deepgram": lambda: DeepgramSTT(api_key=settings.AI_PROVIDERS["deepgram"]["api_key"]),
    "assemblyai": lambda: AssemblyAISTT(api_key=settings.AI_PROVIDERS["assemblyai"]["api_key"]),
    "google": lambda: GoogleSTT(api_key=settings.AI_PROVIDERS["google"]["api_key"]),
    "demo": DemoSTT,
}
TTS_CLASSES = {
    "openai": lambda: OpenAITTS(api_key=settings.AI_PROVIDERS["openai"]["api_key"]),
    "elevenlabs": lambda: ElevenLabsTTS(api_key=settings.AI_PROVIDERS["elevenlabs"]["api_key"]),
    "azure": lambda: AzureTTS(api_key=settings.AI_PROVIDERS["azure"]["api_key"], region=settings.AI_PROVIDERS["azure"]["region"]),
    "google": lambda: GoogleTTS(api_key=settings.AI_PROVIDERS["google"]["api_key"]),
    "demo": DemoTTS,
}


def _resolve(kind: str, name: str, factories: dict):
    info = catalog.get_provider_info(kind, name)
    if info is None or not info["enabled"]:
        raise ProviderError(f"The {kind.upper()} provider '{name}' is not available.")
    if name not in factories:
        raise ProviderError(f"{info['display_name']} is not available for {kind.upper()} yet.")
    if not info["configured"]:
        raise ProviderNotConfigured(
            f"No API key is configured on the server for {info['display_name']}. "
            "Choose another provider or ask the administrator to add the key."
        )
    return factories[name]()


def get_llm_provider(name: str) -> LLMProvider:
    return _resolve(catalog.LLM, name, LLM_CLASSES)


def get_stt_provider(name: str) -> STTProvider:
    return _resolve(catalog.STT, name, STT_CLASSES)


def get_tts_provider(name: str) -> TTSProvider:
    return _resolve(catalog.TTS, name, TTS_CLASSES)
