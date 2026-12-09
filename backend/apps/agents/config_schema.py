"""
Validation of an agent's structured settings (handoff, lead capture, widget, voice, FAQs ...).

Each `clean_*` function takes what the client sent and returns a complete, normalised dict: missing keys get their
defaults, unknown keys are rejected with a message that lists the allowed ones (so typos are not silently ignored).
Errors are DRF ValidationErrors and read like sentences the dashboard can show.
"""
import re

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator, validate_email
from rest_framework import serializers

from apps.knowledge.netsafety import UnsafeURLError, check_url
from apps.providers import catalog
from apps.providers.base import MODEL_ID_RE

from . import defaults

HTTP_URL = URLValidator(schemes=["http", "https"])
PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-()]{5,19}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
VOICE_RE = re.compile(r"^[A-Za-z0-9._: \-]{0,100}$")
LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")

HANDOFF_METHODS = ("contact_form", "email", "phone", "live_agent", "crm")
HANDOFF_TRIGGERS = ("customer_requests_human", "cannot_answer", "sales_inquiry", "complaint", "complex_issue")
LEAD_FIELDS = ("name", "email", "phone", "company", "requirements")
ESCALATION_ACTIONS = ("handoff", "collect_lead", "end_conversation")
WIDGET_MODES = ("light", "dark", "auto")
WIDGET_POSITIONS = ("bottom-right", "bottom-left")
WIDGET_SIZES = ("small", "medium", "large")
HOURS_MODES = ("always", "website_hours")

MAX_FAQS = 200
MAX_TOPICS = 50
MAX_RULES = 30


def fail(message):
    raise serializers.ValidationError(message)


# --------------------------------------------------------------------------- small value checks
def _known(value, allowed, where):
    if not isinstance(value, dict):
        fail(f"{where} must be an object.")
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        fail(f"Unknown setting(s) in {where}: {', '.join(unknown)}. Allowed: {', '.join(sorted(allowed))}.")
    return value


def _text(value, name, max_len, *, blank=True):
    if value is None:
        value = ""
    if not isinstance(value, str):
        fail(f"{name} must be text.")
    value = value.strip()
    if not value and not blank:
        fail(f"{name} cannot be empty.")
    if len(value) > max_len:
        fail(f"{name} must be at most {max_len} characters.")
    return value


def _bool(value, name):
    if not isinstance(value, bool):
        fail(f"{name} must be true or false.")
    return value


def _choice(value, name, choices):
    if value not in choices:
        fail(f"{name} must be one of: {', '.join(choices)}.")
    return value


def _int(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
        fail(f"{name} must be a whole number.")
    value = int(value)
    if not low <= value <= high:
        fail(f"{name} must be between {low} and {high}.")
    return value


def _number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(f"{name} must be a number.")
    if not low <= value <= high:
        fail(f"{name} must be between {low} and {high}.")
    return float(value)


def _email(value, name):
    value = _text(value, name, 254)
    if value:
        try:
            validate_email(value)
        except DjangoValidationError:
            fail(f"{name} is not a valid email address.")
    return value


def _phone(value, name):
    value = _text(value, name, 30)
    if value and not PHONE_RE.match(value):
        fail(f"{name} is not a valid phone number.")
    return value


def _url(value, name, *, public_only=False):
    value = _text(value, name, 500)
    if value:
        try:
            HTTP_URL(value)
        except DjangoValidationError:
            fail(f"{name} must be a valid http:// or https:// address.")
        if public_only:
            try:
                check_url(value, resolve=False)
            except UnsafeURLError as exc:
                fail(f"{name}: {exc}")
    return value


def _list(value, name, max_items):
    if value is None:
        return []
    if not isinstance(value, list):
        fail(f"{name} must be a list.")
    if len(value) > max_items:
        fail(f"{name} can have at most {max_items} items.")
    return value


def _choices_list(value, name, choices):
    items = _list(value, name, len(choices))
    out = []
    for item in items:
        _choice(item, name, choices)
        if item not in out:
            out.append(item)
    return out


# --------------------------------------------------------------------------- lists on the agent itself
def clean_faqs(value):
    out = []
    for i, item in enumerate(_list(value, "faqs", MAX_FAQS), 1):
        item = _known(item, {"question", "answer"}, f"FAQ #{i}")
        out.append(
            {
                "question": _text(item.get("question"), f"FAQ #{i} question", 500, blank=False),
                "answer": _text(item.get("answer"), f"FAQ #{i} answer", 5000, blank=False),
            }
        )
    return out


def clean_restricted_topics(value):
    out, seen = [], set()
    for item in _list(value, "restricted_topics", MAX_TOPICS):
        topic = _text(item, "A restricted topic", 200, blank=False)
        if topic.lower() not in seen:
            seen.add(topic.lower())
            out.append(topic)
    return out


def clean_escalation_rules(value):
    """Each rule says when to escalate and what to do. A plain string means 'hand off when this happens'."""
    out = []
    for i, item in enumerate(_list(value, "escalation_rules", MAX_RULES), 1):
        if isinstance(item, str):
            item = {"condition": item}
        item = _known(item, {"condition", "action"}, f"Escalation rule #{i}")
        out.append(
            {
                "condition": _text(item.get("condition"), f"Escalation rule #{i} condition", 300, blank=False),
                "action": _choice(item.get("action", "handoff"), f"Escalation rule #{i} action", ESCALATION_ACTIONS),
            }
        )
    return out


# --------------------------------------------------------------------------- handoff / leads
def clean_handoff_config(value):
    d = _known(
        value,
        {"enabled", "method", "email", "phone", "form_url", "crm_webhook_url", "message", "triggers"},
        "handoff_config",
    )
    out = {
        "enabled": _bool(d.get("enabled", False), "handoff_config.enabled"),
        "method": _choice(d.get("method", "contact_form"), "handoff_config.method", HANDOFF_METHODS),
        "email": _email(d.get("email"), "handoff_config.email"),
        "phone": _phone(d.get("phone"), "handoff_config.phone"),
        "form_url": _url(d.get("form_url"), "handoff_config.form_url"),
        # the CRM address is called by the server later, so obviously internal addresses are refused up front
        "crm_webhook_url": _url(d.get("crm_webhook_url"), "handoff_config.crm_webhook_url", public_only=True),
        "message": _text(d.get("message", defaults.HANDOFF_MESSAGE), "handoff_config.message", 500),
        "triggers": _choices_list(d.get("triggers", list(HANDOFF_TRIGGERS)), "handoff_config.triggers", HANDOFF_TRIGGERS),
    }
    if out["enabled"]:
        if out["method"] == "email" and not out["email"]:
            fail("handoff_config.email is required when the handoff method is 'email'.")
        if out["method"] == "phone" and not out["phone"]:
            fail("handoff_config.phone is required when the handoff method is 'phone'.")
        if not out["triggers"]:
            fail("handoff_config.triggers needs at least one trigger when handoff is enabled.")
    return out


def clean_lead_config(value):
    d = _known(value, {"enabled", "fields", "required_fields", "prompt", "success_message"}, "lead_config")
    fields = _choices_list(d.get("fields", ["name", "email"]), "lead_config.fields", LEAD_FIELDS)
    required = _choices_list(d.get("required_fields", ["name", "email"]), "lead_config.required_fields", LEAD_FIELDS)
    out = {
        "enabled": _bool(d.get("enabled", False), "lead_config.enabled"),
        "fields": fields,
        "required_fields": required,
        "prompt": _text(d.get("prompt", defaults.LEAD_PROMPT), "lead_config.prompt", 500),
        "success_message": _text(d.get("success_message", defaults.LEAD_SUCCESS), "lead_config.success_message", 300),
    }
    if out["enabled"] and not fields:
        fail("lead_config.fields needs at least one field when lead capture is enabled.")
    extra = [f for f in required if f not in fields]
    if extra:
        fail(f"lead_config.required_fields has {', '.join(extra)} which is not in lead_config.fields.")
    return out


# --------------------------------------------------------------------------- chat widget
def clean_widget_config(value):
    d = _known(
        value,
        {"name", "avatar_url", "theme", "position", "size", "suggested_questions", "show_branding", "brand_name"},
        "widget_config",
    )
    theme = _known(d.get("theme", {}), {"primary_color", "mode"}, "widget_config.theme")
    color = _text(theme.get("primary_color", "#2563EB"), "widget_config.theme.primary_color", 7)
    if not COLOR_RE.match(color):
        fail("widget_config.theme.primary_color must look like #2563EB.")
    questions = []
    for item in _list(d.get("suggested_questions"), "widget_config.suggested_questions", 6):
        question = _text(item, "A suggested question", 120, blank=False)
        if question not in questions:
            questions.append(question)
    return {
        "name": _text(d.get("name"), "widget_config.name", 60),
        "avatar_url": _url(d.get("avatar_url"), "widget_config.avatar_url"),
        "theme": {"primary_color": color, "mode": _choice(theme.get("mode", "light"), "widget_config.theme.mode", WIDGET_MODES)},
        "position": _choice(d.get("position", "bottom-right"), "widget_config.position", WIDGET_POSITIONS),
        "size": _choice(d.get("size", "medium"), "widget_config.size", WIDGET_SIZES),
        "suggested_questions": questions,
        "show_branding": _bool(d.get("show_branding", True), "widget_config.show_branding"),
        "brand_name": _text(d.get("brand_name"), "widget_config.brand_name", 60),
    }


# --------------------------------------------------------------------------- voice
VOICE_KEYS = {
    "stt_provider", "stt_model", "tts_provider", "tts_model", "tts_voice", "accent", "speed", "greeting",
    "conversation_flow", "call_behavior", "transfer", "business_hours", "fallback_message",
}  # fmt: skip
# changing a provider makes the old model / voice name meaningless, so they fall back to the new provider's default
RESET_ON_PROVIDER_CHANGE = {"stt_provider": ("stt_model",), "tts_provider": ("tts_model", "tts_voice")}


def _speech_provider(cat, kind, value, name):
    value = _text(value, name, 40, blank=False)
    info = catalog.get_provider_info(kind, value, cat)
    if info is None or not info["enabled"]:
        options = [i["name"] for i in cat[kind] if i["enabled"]]
        fail(f"{name}: '{value}' is not available. Choose one of: {', '.join(options)}.")
    return info


def clean_voice_config(value, company=""):
    d = _known(value, VOICE_KEYS, "voice_config")
    cat = catalog.get_catalog()
    stt = _speech_provider(cat, "stt", d.get("stt_provider") or catalog.default_provider("stt", cat), "voice_config.stt_provider")
    tts = _speech_provider(cat, "tts", d.get("tts_provider") or catalog.default_provider("tts", cat), "voice_config.tts_provider")

    def model(key, info):
        raw = _text(d.get(key) or info["default_model"], f"voice_config.{key}", 100)
        if raw and not MODEL_ID_RE.match(raw):
            fail(f"voice_config.{key} is not a valid model name.")
        return raw

    default_voice = tts["voices"][0] if tts["voices"] else ""
    voice = _text(d.get("tts_voice") or default_voice, "voice_config.tts_voice", 100)
    if not VOICE_RE.match(voice):
        fail("voice_config.tts_voice contains characters that are not allowed.")

    behaviour = _known(d.get("call_behavior", {}), {"max_duration_seconds", "silence_timeout_seconds", "allow_interruptions"}, "voice_config.call_behavior")
    transfer = _known(d.get("transfer", {}), {"enabled", "phone"}, "voice_config.transfer")
    hours = _known(d.get("business_hours", {}), {"mode", "outside_hours_message"}, "voice_config.business_hours")

    out = {
        "stt_provider": stt["name"],
        "stt_model": model("stt_model", stt),
        "tts_provider": tts["name"],
        "tts_model": model("tts_model", tts),
        "tts_voice": voice,
        "accent": _text(d.get("accent"), "voice_config.accent", 40),
        "speed": _number(d.get("speed", 1.0), "voice_config.speed", 0.5, 2.0),
        "greeting": _text(d.get("greeting", defaults.default_greeting(company or "our company")), "voice_config.greeting", 500),
        "conversation_flow": _text(d.get("conversation_flow"), "voice_config.conversation_flow", 4000),
        "call_behavior": {
            "max_duration_seconds": _int(behaviour.get("max_duration_seconds", 600), "voice_config.call_behavior.max_duration_seconds", 60, 3600),
            "silence_timeout_seconds": _int(behaviour.get("silence_timeout_seconds", 10), "voice_config.call_behavior.silence_timeout_seconds", 3, 60),
            "allow_interruptions": _bool(behaviour.get("allow_interruptions", True), "voice_config.call_behavior.allow_interruptions"),
        },
        "transfer": {
            "enabled": _bool(transfer.get("enabled", False), "voice_config.transfer.enabled"),
            "phone": _phone(transfer.get("phone"), "voice_config.transfer.phone"),
        },
        "business_hours": {
            "mode": _choice(hours.get("mode", "always"), "voice_config.business_hours.mode", HOURS_MODES),
            "outside_hours_message": _text(hours.get("outside_hours_message", defaults.OUTSIDE_HOURS), "voice_config.business_hours.outside_hours_message", 300),
        },
        "fallback_message": _text(d.get("fallback_message", defaults.FALLBACK), "voice_config.fallback_message", 300),
    }
    if out["transfer"]["enabled"] and not out["transfer"]["phone"]:
        fail("voice_config.transfer.phone is required when call transfer is enabled.")
    return out


# --------------------------------------------------------------------------- partial updates
def merge_config(current, incoming):
    """
    PATCH semantics for a settings object: keys that are sent replace the stored ones (nested objects are merged key by
    key), keys that are not sent are kept, and `null` resets a key to its default.
    """
    if not isinstance(incoming, dict) or not isinstance(current, dict):
        return incoming
    merged = dict(current)
    for key, new in incoming.items():
        if new is None:
            merged.pop(key, None)
        elif isinstance(new, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_config(merged[key], new)
        else:
            merged[key] = new
    return merged


def merge_voice_config(current, incoming):
    merged = merge_config(current, incoming)
    if isinstance(incoming, dict) and isinstance(merged, dict):
        for provider_key, dependants in RESET_ON_PROVIDER_CHANGE.items():
            if incoming.get(provider_key) and incoming[provider_key] != (current or {}).get(provider_key):
                for key in dependants:
                    if key not in incoming:
                        merged.pop(key, None)
    return merged
