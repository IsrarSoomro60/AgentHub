"""Starting text for new agents, so a working agent needs as few steps as possible (Create -> Test -> Publish)."""

INSTRUCTIONS = (
    "You are a professional customer support assistant for {company}. Answer questions using the company's "
    "knowledge base. If you don't know the answer, do not make up information. Offer to connect the customer "
    "with a human representative."
)
VOICE_ADDENDUM = (
    " You are speaking on a phone call, so keep answers short (one to three sentences), natural and easy to say "
    "out loud. Do not use lists, markdown or web addresses."
)
WELCOME = "Hi! I'm the virtual assistant for {company}. How can I help you today?"
GREETING = "Hello, thanks for calling {company}. How can I help you?"
HANDOFF_MESSAGE = "Let me connect you with a member of our team."
LEAD_PROMPT = "Would you like our team to contact you? I just need a few details."
LEAD_SUCCESS = "Thank you! Our team will be in touch soon."
FALLBACK = "I'm sorry, I didn't catch that. Could you say it again?"
OUTSIDE_HOURS = "We're closed right now. Please call back during business hours."
TRANSFER_MESSAGE = "Please hold while I transfer you to our team."
GOODBYE = "Thank you for calling. Goodbye."
GOODBYE_TIME_LIMIT = "We have reached the maximum length for this call. Thank you for calling. Goodbye."
GOODBYE_NO_INPUT = "I haven't heard anything, so I'll end the call now. Please call again any time. Goodbye."
GOODBYE_ERROR = "I'm having trouble on my side, so I'll end the call now. Please try again later. Goodbye."


def default_instructions(agent_type: str, company: str) -> str:
    text = INSTRUCTIONS.format(company=company)
    return text + VOICE_ADDENDUM if agent_type == "voice" else text


def default_welcome(company: str) -> str:
    return WELCOME.format(company=company)


def default_greeting(company: str) -> str:
    return GREETING.format(company=company)
