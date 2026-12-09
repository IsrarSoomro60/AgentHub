"""Signed, expiring tokens for email verification and password reset (no DB table needed)."""
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

EMAIL_VERIFY_SALT = "accounts.email-verify"
EMAIL_VERIFY_MAX_AGE = 60 * 60 * 24 * 3  # 3 days


def make_email_verification_token(user):
    return signing.dumps({"uid": str(user.pk), "email": user.email}, salt=EMAIL_VERIFY_SALT)


def read_email_verification_token(token):
    """Returns the payload dict, or None if invalid/expired."""
    try:
        return signing.loads(token, salt=EMAIL_VERIFY_SALT, max_age=EMAIL_VERIFY_MAX_AGE)
    except signing.BadSignature:  # also covers SignatureExpired
        return None


def make_password_reset_parts(user):
    """uid + token. Django's generator invalidates the token once the password changes."""
    uid = urlsafe_base64_encode(force_bytes(str(user.pk)))
    return uid, default_token_generator.make_token(user)


def decode_uid(uid):
    try:
        return force_str(urlsafe_base64_decode(uid))
    except (TypeError, ValueError, OverflowError):
        return None


def frontend_link(path, **params):
    from urllib.parse import urlencode

    return f"{settings.FRONTEND_URL.rstrip('/')}/{path.lstrip('/')}?{urlencode(params)}"
