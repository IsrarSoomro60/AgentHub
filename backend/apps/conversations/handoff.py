"""
Telling the team that a customer needs a person.

When a conversation is handed to a human (the customer asked, a complaint was detected, or a call was transferred) the
visitor is shown the contact options at once. This module additionally notifies the team, as the agent's handoff
settings say:

    method "email"  -> an email with the reason, the visitor's details and the recent messages
    method "crm"    -> a JSON POST to `crm_webhook_url` (checked again here so it cannot reach internal addresses)
    other methods   -> nothing to send (contact form, phone and live agent are things the visitor uses)

The result is written to the agent's log (`handoff_delivered` / `handoff_delivery_failed`), so the dashboard shows whether
the team was told. Webhook calls are retried a few times in the background.
"""
import logging
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from apps.knowledge.netsafety import UnsafeURLError, check_url

from .models import AgentLog, Conversation

logger = logging.getLogger(__name__)
MESSAGES_SENT = 20
WEBHOOK_TIMEOUT = (5, 10)


class DeliveryError(Exception):
    """Delivery failed. `message` is safe to show in the log; `retryable` says whether trying again can help."""

    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.message = message
        self.retryable = retryable


def _one_line(text):
    return " ".join(str(text).split())


def _transcript(conversation, limit=MESSAGES_SENT):
    rows = conversation.messages.filter(error="").exclude(role="system").order_by("-created_at")[:limit]
    return [{"role": m.role, "content": m.content, "created_at": m.created_at.isoformat()} for m in reversed(list(rows))]


def _dashboard_url(conversation):
    return f"{settings.FRONTEND_URL.rstrip('/')}/conversations/{conversation.pk}"


def build_payload(conversation, reason):
    lead = conversation.leads.first()
    return {
        "event": "handoff.requested",
        "reason": reason,
        "agent": {"id": str(conversation.agent_id), "name": conversation.agent.name},
        "conversation": {
            "id": str(conversation.pk), "channel": conversation.channel, "started_at": conversation.started_at.isoformat(),
            "page_url": conversation.page_url, "dashboard_url": _dashboard_url(conversation),
        },
        "visitor": {"name": conversation.visitor_name, "email": conversation.visitor_email},
        "lead": {"name": lead.name, "email": lead.email, "phone": lead.phone, "company": lead.company, "requirements": lead.requirements} if lead else None,
        "messages": _transcript(conversation),
    }  # fmt: skip


def send_email(conversation, reason, to):
    payload = build_payload(conversation, reason)
    lines = [
        f"A customer needs a person ({_one_line(reason) or 'handoff requested'}).",
        "",
        f"Agent: {_one_line(conversation.agent.name)}",
        f"Channel: {conversation.channel}",
    ]
    visitor = payload["visitor"]
    if visitor["name"] or visitor["email"]:
        lines.append(f"Visitor: {_one_line(visitor['name'])} {_one_line(visitor['email'])}".rstrip())
    if conversation.page_url:
        lines.append(f"Page: {_one_line(conversation.page_url)}")
    if payload["lead"]:
        lead = payload["lead"]
        lines.append(f"Contact details: {_one_line(lead['name'])} {_one_line(lead['email'])} {_one_line(lead['phone'])}".rstrip())
    lines += ["", "Recent messages:"] + [f"{m['role'].capitalize()}: {m['content']}" for m in payload["messages"]]
    lines += ["", f"Open the conversation: {payload['conversation']['dashboard_url']}"]
    try:
        send_mail(
            subject=f"Handoff request: {_one_line(conversation.agent.name)}"[:150], message="\n".join(lines),
            from_email=settings.DEFAULT_FROM_EMAIL, recipient_list=[to],
        )  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - mail servers fail in many ways; none must break the conversation
        raise DeliveryError(f"The email could not be sent ({type(exc).__name__}).", retryable=True)


def post_webhook(url, payload):
    """POST JSON to a customer-chosen address: public addresses only, no redirects, short timeouts."""
    try:
        check_url(url)
    except UnsafeURLError as exc:
        raise DeliveryError(f"The CRM address is not allowed: {exc}")
    try:
        response = requests.post(
            url, json=payload, timeout=WEBHOOK_TIMEOUT, allow_redirects=False,
            headers={"User-Agent": "AIPlatform-Webhook/1.0", "X-AIPlatform-Event": payload["event"]},
        )  # fmt: skip
    except requests.RequestException as exc:
        raise DeliveryError(f"The CRM could not be reached ({type(exc).__name__}).", retryable=True)
    if response.status_code >= 500 or response.status_code == 429:
        raise DeliveryError(f"The CRM answered with HTTP {response.status_code}.", retryable=True)
    if not 200 <= response.status_code < 300:  # includes redirects, which are never followed
        raise DeliveryError(f"The CRM answered with HTTP {response.status_code}.")


def _log(conversation, event, level="info", **detail):
    AgentLog.objects.create(
        organization_id=conversation.organization_id, agent_id=conversation.agent_id, conversation=conversation, level=level, event=event, detail=detail
    )  # fmt: skip


def run_delivery(conversation_id, reason="") -> str:
    """Do the delivery once. Returns 'sent', 'skipped' or 'failed'; raises DeliveryError only when a retry may help."""
    conversation = Conversation.objects.select_related("agent").filter(pk=conversation_id).first()
    if conversation is None:
        return "skipped"
    cfg = conversation.agent.handoff_config or {}
    method = cfg.get("method")
    if not cfg.get("enabled") or method not in ("email", "crm"):
        return "skipped"
    try:
        if method == "email":
            if not cfg.get("email"):
                raise DeliveryError("No handoff email address is set.")
            send_email(conversation, reason, cfg["email"])
            target = cfg["email"].split("@")[-1]
        else:
            if not cfg.get("crm_webhook_url"):
                raise DeliveryError("No CRM webhook address is set.")
            post_webhook(cfg["crm_webhook_url"], build_payload(conversation, reason))
            target = urlparse(cfg["crm_webhook_url"]).hostname or ""
    except DeliveryError as exc:
        _log(conversation, "handoff_delivery_failed", level="error", method=method, message=exc.message, retryable=exc.retryable)
        if exc.retryable:
            raise
        return "failed"
    _log(conversation, "handoff_delivered", method=method, target=target)
    return "sent"


def deliver(conversation, reason=""):
    """Tell the team after the current transaction commits. Runs in the background unless HANDOFF_DELIVER_INLINE is set."""

    def start():
        from .tasks import deliver_handoff_task

        if settings.HANDOFF_DELIVER_INLINE:
            try:
                run_delivery(conversation.pk, reason)
            except DeliveryError:
                pass  # already in the log; no background worker to retry in this mode
            return
        try:
            deliver_handoff_task.delay(str(conversation.pk), reason)
        except Exception:  # noqa: BLE001 - e.g. Redis is down; the visitor's chat must not fail
            logger.exception("Could not queue handoff delivery for %s", conversation.pk)
            _log(conversation, "handoff_delivery_failed", level="error", message="The delivery could not be queued.", retryable=False)

    transaction.on_commit(start)
