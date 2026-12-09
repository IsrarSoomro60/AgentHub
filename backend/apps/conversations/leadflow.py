"""
Lead capture inside a conversation (chat or voice call), with plain rules instead of an AI model, so it behaves the same
with every provider and is easy to predict.

    1. The visitor shows interest ("contact me", "I'd like a quote") -> the agent starts asking for details.
       A softer sign ("how much is it?") -> the agent answers normally, then offers once: "Would you like our team to
       contact you?". "Yes" starts the questions, "no" ends the offer.
    2. The agent asks for the configured fields one at a time (name, email, phone, company, requirements), checks each
       answer, and asks again with a hint when it does not look right. Optional fields can be skipped.
    3. Everything collected is saved as ONE lead linked to the conversation, and the success message is said.

The visitor can always back out ("never mind"), ask a question instead of answering (it is answered, then the pending
question is asked again), or hand over to a person (that rule runs before this one). The progress of a conversation is
kept in `conversation.metadata["lead"]`.
"""
import re
from dataclasses import dataclass

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email

from apps.agents import defaults

from .models import AgentLog, Conversation, Lead

FIELD_ORDER = ("name", "email", "phone", "company", "requirements")
QUESTIONS = {
    "name": "May I have your name?",
    "email": "What is your email address?",
    "phone": "What is your phone number?",
    "company": "Which company are you with?",
    "requirements": "What are you looking for? Tell me a little about your requirements.",
}
MAX_TRIES = 3
SOURCE_BY_CHANNEL = {"widget": "chatbot", "playground": "playground", "voice": "voice", "api": "api"}
SOURCES = ("chatbot", "voice", "playground", "api", "manual")

EXPLICIT_RE = re.compile(
    r"\b(contact me|call me|call back|callback|reach me|get back to me|email me|e-mail me|talk to sales|speak (?:to|with) sales|"
    r"sales (?:team|rep|person)|request (?:a )?(?:quote|demo|callback|call)|sign me up|book (?:a )?(?:demo|call|meeting|consultation)|"
    r"leave my (?:details|number|email)|have someone (?:contact|call))\b",
    re.IGNORECASE,
)
SOFT_RE = re.compile(r"\b(quote|pricing|prices?|how much|demo|free trial|buy|purchase|interested in|sign up|subscribe)\b", re.IGNORECASE)
YES_RE = re.compile(r"^\s*(yes|yeah|yep|yup|sure|ok(?:ay)?|please|go ahead|of course|definitely|y)\b", re.IGNORECASE)
NO_RE = re.compile(r"^\s*(no|nope|nah|not now|no thanks|no thank you|maybe later|not really)\b", re.IGNORECASE)
CANCEL_RE = re.compile(r"\b(cancel|never ?mind|forget it|stop asking|no thanks|no thank you|not interested|don'?t want to)\b", re.IGNORECASE)
SKIP_RE = re.compile(r"^\s*(skip|pass|none|n/?a|not now|rather not|i'?d rather not|i don'?t have (?:one|any)|don'?t have)\b", re.IGNORECASE)
QUESTION_RE = re.compile(r"(\?|^\s*(?:what|who|when|where|why|how|do|does|can|could|is|are|will|would)\b)", re.IGNORECASE)

NUMBER_WORDS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")


@dataclass
class Step:
    """`reply` is said instead of the normal answer; `append` is added after the normal answer; `lead` is set when saved."""

    reply: str = ""
    append: str = ""
    lead: Lead | None = None


# --------------------------------------------------------------------------- reading what the visitor said
def normalize_spoken_email(text: str) -> str:
    """'john at gmail dot com' -> 'john@gmail.com' (what a speech recogniser may write for a spoken address)."""
    spoken = re.sub(r"\s+(?:at|@)\s+", "@", text, flags=re.IGNORECASE)
    spoken = re.sub(r"\s+dot\s+", ".", spoken, flags=re.IGNORECASE)
    spoken = re.sub(r"\s+underscore\s+", "_", spoken, flags=re.IGNORECASE)
    spoken = re.sub(r"\s+(?:dash|hyphen)\s+", "-", spoken, flags=re.IGNORECASE)
    return re.sub(r"\s*([@.])\s*", r"\1", spoken)


def extract_email(text):
    for candidate in (text, normalize_spoken_email(text)):
        match = EMAIL_RE.search(candidate)
        if match:
            email = match.group(0).strip(".").lower()
            try:
                validate_email(email)
            except DjangoValidationError:
                continue
            if len(email) <= 254:
                return email, ""
    return None, "That does not look like an email address. Please say it like name@example.com."


def extract_phone(text):
    words = [NUMBER_WORDS.get(w.lower(), w) for w in re.findall(r"[A-Za-z]+|[\d+()\-.]+", text)]
    joined = " ".join(words)
    match = re.search(r"\+?\d[\d\s().\-]{5,}\d", joined)
    if match:
        digits = re.sub(r"\D", "", match.group(0))
        if 7 <= len(digits) <= 15:
            return ("+" if match.group(0).lstrip().startswith("+") else "") + digits, ""
    return None, "That does not look like a phone number. Please give the digits, including the area code."


NAME_PREFIX = re.compile(r"^(?:my name is|my name's|name is|i am|i'm|im|this is|it's|its|call me|they call me)\s+", re.IGNORECASE)
NAME_WORD = re.compile(r"^[^\W\d_]+(?:[-'’.][^\W\d_]+)*\.?$")


NOT_NAMES = {"no", "nope", "nah", "yes", "yeah", "yep", "ok", "okay", "sure", "skip", "none", "nothing", "hello", "hi", "hey", "thanks", "thank", "please", "what", "why", "how", "cancel", "stop"}


def extract_name(text):
    cleaned = re.sub(r"\s+(?:here|speaking)$", "", NAME_PREFIX.sub("", text.strip()), flags=re.IGNORECASE).strip(" .,!")
    words = cleaned.split()
    if not 1 <= len(words) <= 5 or len(cleaned) > 80 or not all(NAME_WORD.match(w) for w in words) or (len(words) == 1 and words[0].lower().strip(".") in NOT_NAMES):
        return None, "Sorry, I did not catch your name. Could you say it again?"
    return " ".join(w.capitalize() if w.islower() else w for w in words), ""


COMPANY_PREFIX = re.compile(r"^(?:i work (?:at|for)|i'm with|i am with|my company is|my company's|company is|we are|we're|from|at)\s+", re.IGNORECASE)


def extract_company(text):
    cleaned = COMPANY_PREFIX.sub("", text.strip()).strip(" .,!")
    if not 2 <= len(cleaned) <= 120 or "?" in cleaned:
        return None, "Sorry, I did not catch the company name."
    return cleaned, ""


def extract_requirements(text):
    cleaned = text.strip()
    if len(cleaned) < 3:
        return None, "Could you tell me a little more about what you need?"
    return cleaned[:1000], ""


EXTRACTORS = {"name": extract_name, "email": extract_email, "phone": extract_phone, "company": extract_company, "requirements": extract_requirements}


def clean_value(field, text):
    """(value, error) for one field. Also used by the website's lead form so both paths agree."""
    return EXTRACTORS[field](text or "")


# --------------------------------------------------------------------------- state
def config(agent):
    cfg = agent.lead_config or {}
    fields = [f for f in FIELD_ORDER if f in (cfg.get("fields") or [])]
    if not cfg.get("enabled") or not fields:
        return None
    return {"fields": fields, "required": set(cfg.get("required_fields") or []), "prompt": cfg.get("prompt") or defaults.LEAD_PROMPT, "success": cfg.get("success_message") or defaults.LEAD_SUCCESS}


def _save_state(conversation, state):
    meta = dict(conversation.metadata or {})
    meta["lead"] = state
    Conversation.objects.filter(pk=conversation.pk).update(metadata=meta)
    conversation.metadata = meta


def _ask(field, required):
    return QUESTIONS[field] + ("" if field in required else " You can say skip.")


def _log(agent, conversation, event, **detail):
    AgentLog.objects.create(organization_id=agent.organization_id, agent=agent, conversation=conversation, event=event, detail=detail)


# --------------------------------------------------------------------------- the two entry points used by the chat engine
def handle_user_message(agent, conversation, text) -> Step | None:
    """Look at what the visitor just said. None means the lead flow has nothing to do and the normal answer follows."""
    cfg = config(agent)
    if cfg is None or conversation.leads.exists():
        return None
    state = dict((conversation.metadata or {}).get("lead") or {})
    stage = state.get("stage")
    explicit = bool(EXPLICIT_RE.search(text))

    if stage == "collecting":
        return _collect(agent, conversation, text, state, cfg)
    if stage == "offered":
        if YES_RE.match(text):
            return _start(agent, conversation, cfg, "Great! ")
        if NO_RE.match(text):
            _save_state(conversation, {**state, "stage": "declined"})
            return Step(reply="No problem. Is there anything else I can help you with?")
        _save_state(conversation, {**state, "stage": "idle"})  # they asked something else: stop waiting for an answer
    if explicit and stage != "done":
        return _start(agent, conversation, cfg, "Sure! ")
    return None


def offer_after_answer(agent, conversation, text) -> str:
    """After a normal answer to a buying question, offer contact once per conversation. Returns text to add, or ''."""
    cfg = config(agent)
    if cfg is None or conversation.leads.exists() or not SOFT_RE.search(text):
        return ""
    state = (conversation.metadata or {}).get("lead") or {}
    if state.get("stage") or state.get("offered"):
        return ""
    _save_state(conversation, {"stage": "offered", "offered": True})
    return cfg["prompt"]


# --------------------------------------------------------------------------- collecting
def _start(agent, conversation, cfg, lead_in):
    first = cfg["fields"][0]
    _save_state(conversation, {"stage": "collecting", "field": first, "data": {}, "tries": 0, "offered": True})
    _log(agent, conversation, "lead_started")
    return Step(reply=lead_in + _ask(first, cfg["required"]))


def _next_field(cfg, current):
    fields = cfg["fields"]
    return fields[fields.index(current) + 1] if fields.index(current) + 1 < len(fields) else None


def _collect(agent, conversation, text, state, cfg):
    field = state["field"]
    required = cfg["required"]
    if field not in cfg["fields"]:  # the settings changed in the middle of the conversation
        return _decline(conversation, state, "I'm sorry, let's leave that for now. How else can I help?")
    if CANCEL_RE.search(text):
        return _decline(conversation, state, "No problem, I won't ask for your details. How else can I help you?")

    value, error = (None, "")
    if SKIP_RE.match(text):
        if field in required:
            error = "I do need this to pass your request on to the team."
        else:
            value = ""  # skipped on purpose
    else:
        value, error = clean_value(field, text)

    if value is None:
        tries = int(state.get("tries", 0)) + 1
        if QUESTION_RE.search(text) and tries < MAX_TRIES:  # they asked something instead: answer it, then ask again
            _save_state(conversation, {**state, "tries": tries})
            return Step(append="Back to your details: " + _ask(field, required))
        if tries >= MAX_TRIES:
            if field in required:
                return _decline(conversation, state, "I'm sorry, I could not get that, so I'll leave it for now. You are welcome to try again any time.")
            value = ""  # an optional field that will not work is dropped
        else:
            _save_state(conversation, {**state, "tries": tries})
            return Step(reply=f"{error} {_ask(field, required)}")

    data = dict(state.get("data") or {})
    if value:
        data[field] = value
    following = _next_field(cfg, field)
    if following:
        _save_state(conversation, {**state, "field": following, "data": data, "tries": 0})
        return Step(reply=_ask(following, required))
    return _finish(agent, conversation, data, cfg)


def _decline(conversation, state, message):
    _save_state(conversation, {"stage": "declined", "offered": True})
    return Step(reply=message)


def store_lead(agent, conversation, data, source):
    """Save the collected details as the conversation's lead (one per conversation: a second submit updates it)."""
    lead = conversation.leads.first() if conversation else None
    if lead is None:
        lead = Lead.objects.create(organization_id=agent.organization_id, agent=agent, conversation=conversation, source=source, **data)
        created = True
    else:
        for field, value in data.items():
            setattr(lead, field, value)
        lead.save()
        created = False
    if conversation is not None:
        changed = {}
        if data.get("name") and not conversation.visitor_name:
            changed["visitor_name"] = data["name"][:160]
        if data.get("email") and not conversation.visitor_email:
            changed["visitor_email"] = data["email"]
        if changed:
            Conversation.objects.filter(pk=conversation.pk).update(**changed)
        _save_state(conversation, {"stage": "done", "offered": True})
    _log(agent, conversation, "lead_captured", lead_id=str(lead.pk), fields=sorted(data), source=source, created=created)
    return lead, created


def _finish(agent, conversation, data, cfg):
    lead, _ = store_lead(agent, conversation, data, SOURCE_BY_CHANNEL.get(conversation.channel, "chatbot"))
    return Step(reply=cfg["success"], lead=lead)
