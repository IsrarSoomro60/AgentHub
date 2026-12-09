import logging

from django.conf import settings
from django.core.mail import send_mail

from .tokens import frontend_link, make_email_verification_token, make_password_reset_parts

logger = logging.getLogger(__name__)


def _send(kind, user, subject, message) -> bool:
    """Send one email. A dead mail server must never break signup or leak which addresses exist, so failure is
    logged (with the user id, not the address) and reported as False; the person can ask for another email."""
    try:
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
