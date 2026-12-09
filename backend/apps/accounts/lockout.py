"""
Brute-force protection for login, and a small per-address limit for emails we send.

Counters live in the shared cache (see CACHE_URL), so they hold across worker processes.

* A person who fails to log in `LOGIN_MAX_FAILURES` times in `LOGIN_LOCK_SECONDS` from one address for one
  email is refused (429, Retry-After) even if the next password is right. Success clears that counter.
* One email address is also limited across all addresses (`LOGIN_MAX_FAILURES_PER_EMAIL` per
  `LOGIN_EMAIL_WINDOW_SECONDS`), which stops a spread-out guessing attack. Trade-off: someone who
  knows an email can lock that account out for the rest of the window; the owner can still reset the
  password through the email link.
"""
import hashlib

from django.conf import settings
from django.core.cache import cache
from rest_framework.exceptions import Throttled
from rest_framework.throttling import BaseThrottle


def client_ip(request) -> str:
    return BaseThrottle().get_ident(request) or "-"


def _key(*parts) -> str:
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]  # never put raw emails in cache keys
    return f"lockout:{digest}"


def clean_email(value) -> str:
    return str(value or "").strip().lower()[:254]


def _count(key) -> int:
    return int(cache.get(key) or 0)


def _bump(key, window) -> int:
    cache.add(key, 0, window)  # starts the window only the first time
    try:
        return cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, window)
        return 1


def _pair_key(email, ip):
    return _key("pair", email, ip)


def _email_key(email):
    return _key("email", email)


def check_login(email, ip):
    """Raise Throttled when this email + address, or this email overall, has failed too often."""
    email = clean_email(email)
    if not email:
        return
    if _count(_pair_key(email, ip)) >= settings.LOGIN_MAX_FAILURES:
        raise Throttled(wait=settings.LOGIN_LOCK_SECONDS, detail="Too many failed login attempts. Try again later.")
    if _count(_email_key(email)) >= settings.LOGIN_MAX_FAILURES_PER_EMAIL:
        raise Throttled(wait=settings.LOGIN_EMAIL_WINDOW_SECONDS, detail="Too many failed login attempts. Try again later or reset your password.")


def record_failure(email, ip):
    email = clean_email(email)
    if not email:
        return
    _bump(_pair_key(email, ip), settings.LOGIN_LOCK_SECONDS)
    _bump(_email_key(email), settings.LOGIN_EMAIL_WINDOW_SECONDS)


def record_success(email, ip):
    cache.delete(_pair_key(clean_email(email), ip))


def allow_email_action(kind, who, limit=None, window=3600) -> bool:
    """Count one send of `kind` for `who`; False once the hourly allowance is used up."""
    limit = settings.EMAILS_PER_ADDRESS_PER_HOUR if limit is None else limit
    return _bump(_key("mail", kind, clean_email(who)), window) <= limit
