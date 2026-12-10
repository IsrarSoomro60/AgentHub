import logging
from email.utils import parseaddr

import requests
from django.conf import settings
from django.core.mail import send_mail

from .tokens import frontend_link, make_email_verification_token, make_password_reset_parts

logger = logging.getLogger(__name__)


def _send_via_brevo(recipient: str, subject: str, message: str) -> None:
    name, addr = parseaddr(settings.DEFAULT_FROM_EMAIL)
    sender = {"email": addr or settings.DEFAULT_FROM_EMAIL}
    if name:
        sender["name"] = name
    resp = requests.post(
        "https://api.brevo.com/v3/smtp/email",
        headers={
            "api-key": settings.BREVO_API_KEY,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        json={
            "sender": sender,
            "to": [{"email": recipient}],
            "subject": subject,
            "textContent": message,
        },
        timeout=settings.EMAIL_TIMEOUT,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Brevo API error {resp.status_code}: {resp.text[:200]}")


def _send_via_webhook(recipient: str, subject: str, message: str) -> None:
    payload = {"to": recipient, "subject": subject, "message": message}
    if getattr(settings, "EMAIL_WEBHOOK_SECRET", ""):
        payload["secret"] = settings.EMAIL_WEBHOOK_SECRET
    resp = requests.post(
        settings.EMAIL_WEBHOOK_URL,
        json=payload,
        timeout=max(settings.EMAIL_TIMEOUT, 15),
        allow_redirects=True,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Email webhook error {resp.status_code}: {resp.text[:200]}")
    try:
        data = resp.json()
    except ValueError:
        raise RuntimeError(f"Email webhook returned non-JSON ({resp.status_code}): {resp.text[:200]}")
    if not data.get("ok"):
        raise RuntimeError(f"Email webhook rejected request: {data.get('error', 'unknown error')}")


def _send(kind, user, subject, message) -> bool:
    """Send one email. A dead mail server must never break signup or leak which addresses exist, so failure is
    logged (with the user id, not the address) and reported as False; the person can ask for another email."""
    try:
        if getattr(settings, "EMAIL_WEBHOOK_URL", ""):
            _send_via_webhook(user.email, subject, message)
        elif getattr(settings, "BREVO_API_KEY", ""):
            _send_via_brevo(user.email, subject, message)
        else:
            send_mail(subject=subject, message=message, from_email=settings.DEFAULT_FROM_EMAIL, recipient_list=[user.email])
        return True
    except Exception:
        logger.exception("Could not send the %s email (user %s)", kind, user.pk)
        return False


def send_verification_email(user) -> bool:
    token = make_email_verification_token(user)
    link = frontend_link("verify-email", token=token)
    return _send(
        "verification", user, "Verify your email",
        f"Hi {user.full_name or user.email},\n\nPlease verify your email address:\n{link}\n\n"
        "This link expires in 3 days. If you did not create an account, ignore this email.",
    )  # fmt: skip


def send_password_reset_email(user) -> bool:
    uid, token = make_password_reset_parts(user)
    link = frontend_link("reset-password", uid=uid, token=token)
    return _send(
        "password reset", user, "Reset your password",
        f"Hi {user.full_name or user.email},\n\nReset your password using this link:\n{link}\n\n"
        "If you did not request this, you can ignore this email.",
    )  # fmt: skip
