"""
What the platform knows about each AI provider: name, which models/voices to suggest, whether it is implemented and
whether the server has a key for it.

* The built-in list lives here in code.
* Platform admins can change it from the admin panel with `ProviderConfig` rows: switch a provider off, mark a default,
  rename it, or suggest extra models (`config = {"models": ["id", {"id": "x", "label": "X"}]}`).
* Model and voice lists are SUGGESTIONS. Providers rename and retire models often, so any valid model id is accepted.
* API keys are never exposed here, only whether one is configured.
"""
from dataclasses import dataclass

from django.conf import settings

from apps.core.models import ProviderConfig

LLM, STT, TTS = "llm", "stt", "tts"
KINDS = (LLM, STT, TTS)


@dataclass(frozen=True)
class ProviderSpec:
    kind: str
    name: str
    display_name: str
    implemented: bool
    models: tuple = ()  # ((id, label), ...)
    voices: tuple = ()  # (id, ...)  only where the provider has a fixed list


SPECS = (
    # --- LLM ---
    ProviderSpec(LLM, "openai", "OpenAI", True, (("gpt-4.1-mini", "GPT-4.1 mini"), ("gpt-5.5", "GPT-5.5"))),
    ProviderSpec(
        LLM,
        "anthropic",
        "Anthropic (Claude)",
        True,
        (("claude-haiku-5-5", "Claude Haiku 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"), ("claude-opus-5-5", "Claude Opus 5.5")),
    ),
    ProviderSpec(LLM, "google", "Google (Gemini)", True, (("gemini-3.5-flash", "Gemini 3.5 Flash"), ("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite"))),
    ProviderSpec(LLM, "local", "Local / self-hosted", True),
    ProviderSpec(LLM, "demo", "Built-in demo (no API key)", True, (("demo", "Demo model"),)),
    # --- speech to text ---
    ProviderSpec(
        STT, "openai", "OpenAI", True,
        (("whisper-1", "Whisper"), ("gpt-4o-transcribe", "GPT-4o Transcribe"), ("gpt-4o-mini-transcribe", "GPT-4o mini Transcribe")),
    ),
    ProviderSpec(STT, "deepgram", "Deepgram", True, (("nova-3", "Nova-3"), ("nova-2", "Nova-2"))),
    ProviderSpec(STT, "assemblyai", "AssemblyAI", True),
    ProviderSpec(STT, "google", "Google (Gemini)", True, (("gemini-3.5-flash", "Gemini 3.5 Flash"), ("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite"))),
    ProviderSpec(STT, "demo", "Built-in demo (typed text only)", True),
    # --- text to speech. Voice lists are suggestions: any valid voice id can be typed in. ---
    ProviderSpec(
        TTS, "elevenlabs", "ElevenLabs", True,
        (("eleven_flash_v2_5", "Flash v2.5 (Fast)"), ("eleven_multilingual_v2", "Multilingual v2")),
        (
            "EXAVITQu4vr4xnSDxMaL",  # Sarah (premade)
            "JBFqnCBsd6RMkjVDRZzb",  # George (premade)
            "Xb7hH8MSUJpSbSDYk0k2",  # Alice (premade)
            "XrExE9yKIg1WjnnlVkGX",  # Matilda (premade)
            "CwhRBWXzGAHq8TQ4Fs17",  # Roger (premade)
        ),
    ),
    ProviderSpec(
        TTS, "openai", "OpenAI", True,
        (("tts-1", "TTS-1"), ("gpt-4o-mini-tts", "GPT-4o mini TTS")),
        ("alloy", "echo", "fable", "onyx", "nova", "shimmer"),
    ),
    ProviderSpec(TTS, "azure", "Microsoft Azure", True, (), ("en-US-JennyNeural", "en-US-GuyNeural", "ur-PK-UzmaNeural", "ur-PK-AsadNeural")),
    ProviderSpec(
        TTS, "google", "Google (Gemini)", True,
        (("gemini-2.5-flash-preview-tts", "Gemini 2.5 Flash TTS"),),
        ("Kore", "Puck", "Charon", "Fenrir", "Aoede", "en-US-Neural2-F", "en-US-Neural2-D"),
    ),
    ProviderSpec(TTS, "demo", "Built-in demo (beeps, no real voice)", True, (), ("demo",)),
)

PREFERENCE = {
    LLM: ("openai", "anthropic", "google", "local"),
    STT: ("openai", "google", "deepgram", "assemblyai"),
    TTS: ("elevenlabs", "openai", "azure", "google"),
}


def is_configured(name: str) -> bool:
    if name == "demo":
        return True
    if name == "local":
        return bool(settings.LOCAL_LLM_BASE_URL)
    cfg = settings.AI_PROVIDERS.get(name, {})
    if name == "azure":  # Azure speech needs the key and the region of the resource
        return bool(cfg.get("api_key") and cfg.get("region"))
    return bool(cfg.get("api_key"))


def _model_entry(item):
    if isinstance(item, str) and item.strip():
        return item.strip(), item.strip()
    if isinstance(item, dict) and str(item.get("id", "")).strip():
        return str(item["id"]).strip(), str(item.get("label") or item["id"]).strip()
    return None


def _build(spec: ProviderSpec, row) -> dict:
    models = list(spec.models)
    if row is not None and isinstance(row.config, dict):
        known = {m[0] for m in models}
        for item in row.config.get("models") or []:
            entry = _model_entry(item)
            if entry and entry[0] not in known:
                models.append(entry)
                known.add(entry[0])

    if spec.kind == LLM:
        default_model = settings.AI_DEFAULT_MODELS.get(spec.name, "") if spec.name != "demo" else "demo"
    else:
        default_model = models[0][0] if models else ""
    if default_model and default_model not in {m[0] for m in models}:
        models.insert(0, (default_model, default_model))

    return {
        "kind": spec.kind,
        "name": spec.name,
        "display_name": (row.display_name if row is not None and row.display_name else spec.display_name),
        "implemented": spec.implemented,
        "configured": is_configured(spec.name),
        "enabled": row.is_enabled if row is not None else True,
        "is_default": bool(row.is_default) if row is not None else False,
        "models": [{"id": i, "label": label} for i, label in models],
        "default_model": default_model,
        "voices": list(spec.voices),
    }


def get_catalog() -> dict:
    rows = {(r.kind, r.name): r for r in ProviderConfig.objects.all()}
    catalog = {kind: [] for kind in KINDS}
    for spec in SPECS:
        catalog[spec.kind].append(_build(spec, rows.get((spec.kind, spec.name))))
    return catalog


def get_provider_info(kind: str, name: str, catalog: dict | None = None) -> dict | None:
    for info in (catalog or get_catalog()).get(kind, []):
        if info["name"] == name:
            return info
    return None


def is_usable(info: dict | None) -> bool:
    return bool(info and info["enabled"] and info["implemented"] and info["configured"])


def default_provider(kind: str, catalog: dict | None = None) -> str:
    """The provider new agents start with: the admin's choice, else the first one with a key, else the demo model."""
    catalog = catalog or get_catalog()
    by_name = {i["name"]: i for i in catalog.get(kind, [])}

    wanted = [settings.DEFAULT_LLM_PROVIDER] if kind == LLM and settings.DEFAULT_LLM_PROVIDER else []
    wanted += [i["name"] for i in catalog.get(kind, []) if i["is_default"]]
    wanted += [n for n in PREFERENCE.get(kind, ()) if n in by_name]
    for name in wanted:
        if name != "demo" and is_usable(by_name.get(name)):
            return name
    return "demo"
