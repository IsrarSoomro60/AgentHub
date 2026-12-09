"""
"Is this agent ready to go live?" Errors block publishing; warnings are advice the person can ignore.

The same result feeds the dashboard checklist (GET agents/{id}/readiness/) and the publish action.
"""
from dataclasses import dataclass, field

from django.db.models import Count, Q

from apps.knowledge.models import KnowledgeSource
from apps.providers import catalog

from .models import Agent


@dataclass
class Readiness:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {"ready": self.ready, "errors": self.errors, "warnings": self.warnings}

    def error(self, code, message, field_name=""):
        self.errors.append({"code": code, "message": message, "field": field_name})

    def warn(self, code, message, field_name=""):
        self.warnings.append({"code": code, "message": message, "field": field_name})


def evaluate(agent: Agent) -> Readiness:
    result = Readiness()
    cat = catalog.get_catalog()
    _check_model(agent, result, cat)
    _check_text(agent, result)
    _check_knowledge(agent, result)
    _check_handoff(agent, result)
    _check_website(agent, result)
    if agent.agent_type in (Agent.AgentType.VOICE, Agent.AgentType.CONVERSATIONAL):
        _check_voice(agent, result, cat)
    return result


def _check_model(agent, result, cat):
    info = catalog.get_provider_info(catalog.LLM, agent.llm_provider, cat)
    if info is None or not info["enabled"]:
        result.error("llm_unavailable", f"The AI provider '{agent.llm_provider}' is not available. Choose another one.", "llm_provider")
    elif not info["configured"]:
        result.error(
            "llm_not_configured",
            f"{info['display_name']} has no API key on the server. Choose another provider or ask the administrator to add the key.",
            "llm_provider",
        )
    elif agent.llm_provider == "demo":
        result.warn(
            "demo_model",
            "This agent uses the built-in demo model, which quotes the knowledge base instead of writing natural answers. "
            "Choose a real AI model before going live.",
            "llm_provider",
        )
    if not agent.model.strip():
        result.error("model_missing", "Choose an AI model.", "model")


def _check_text(agent, result):
    if not agent.system_instructions.strip():
        result.error("instructions_missing", "Write the system instructions that tell the agent how to behave.", "system_instructions")
    if agent.agent_type != Agent.AgentType.VOICE and not agent.welcome_message.strip():
        result.error("welcome_missing", "Write a welcome message for the chat.", "welcome_message")


def _check_knowledge(agent, result):
    has_business_info = bool(agent.business_information.strip())
    kb_ids = list(agent.knowledge_bases.values_list("pk", flat=True))
    if not kb_ids:
        if has_business_info:
            result.warn("no_knowledge_base", "No knowledge base is attached, so the agent will rely on its business information only.", "knowledge_bases")
        else:
            result.error("no_knowledge", "Attach a knowledge base or add business information so the agent has something to answer from.", "knowledge_bases")
        return

    stats = KnowledgeSource.objects.filter(knowledge_base_id__in=kb_ids).aggregate(
        indexed=Count("id", filter=Q(status="indexed", chunk_count__gt=0)),
        failed=Count("id", filter=Q(status="failed")),
        busy=Count("id", filter=Q(status__in=["pending", "processing"])),
    )
    if stats["indexed"] == 0:
        if stats["busy"]:
            message = "The knowledge is still being indexed. Try again in a moment."
        elif stats["failed"]:
            message = "Indexing failed for every knowledge source. Open the knowledge base, check the errors and re-sync."
        else:
            message = "The attached knowledge bases have no content yet. Add a source, such as a website, PDF or FAQ."
        if has_business_info:
            result.warn("knowledge_empty", message + " Until then the agent relies on its business information only.", "knowledge_bases")
        else:
            result.error("knowledge_empty", message, "knowledge_bases")
        return
    if stats["failed"]:
        result.warn("knowledge_source_failed", f"{stats['failed']} knowledge source(s) failed to index and are not used.", "knowledge_bases")
    if stats["busy"]:
        result.warn("knowledge_indexing", f"{stats['busy']} knowledge source(s) are still being indexed.", "knowledge_bases")


def _check_handoff(agent, result):
    if not (agent.handoff_config or {}).get("enabled"):
        result.warn("no_handoff", "Human handoff is not set up, so customers cannot be passed to a person.", "handoff_config")


def _check_website(agent, result):
    if not agent.website.allowed_domains:
        result.warn(
            "open_embed",
            "The website has no allowed domains, so the chat widget could be embedded on any site. Add your domains on the website.",
            "website",
        )


def _check_voice(agent, result, cat):
    voice = agent.voice_config or {}
    for kind, key, label in ((catalog.STT, "stt_provider", "speech-to-text"), (catalog.TTS, "tts_provider", "text-to-speech")):
        info = catalog.get_provider_info(kind, voice.get(key, ""), cat)
        if info is None or not info["enabled"]:
            result.error(f"{kind}_unavailable", f"The {label} provider is not available. Choose another one.", f"voice_config.{key}")
        elif not info["implemented"]:
            result.error(f"{kind}_not_implemented", f"{info['display_name']} is not available for {label} yet. Choose another one.", f"voice_config.{key}")
        elif not info["configured"]:
            result.error(f"{kind}_not_configured", f"{info['display_name']} has no API key on the server for {label}.", f"voice_config.{key}")
        elif info["name"] == "demo":
            what = "only understands typed text" if kind == catalog.STT else "makes beeps instead of a real voice"
            result.warn(f"demo_{kind}", f"The built-in demo {label} {what}. Choose a real provider before going live.", f"voice_config.{key}")
    if not (voice.get("greeting") or "").strip():
        result.error("greeting_missing", "Write a greeting for the start of the call.", "voice_config.greeting")
    if (voice.get("business_hours") or {}).get("mode") == "website_hours" and not agent.website.business_hours:
        result.warn("no_business_hours", "Calls follow the website's business hours, but the website has none set, so the agent will answer at all times.", "voice_config.business_hours")
