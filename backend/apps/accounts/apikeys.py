"""
Organization API keys.

A key lets a server (a CRM, a script, another product) use the API on behalf of one organization without a person
logging in. Send it as `Authorization: Bearer sk_...` or `X-API-Key: sk_...`.

Safe by default: a key works ONLY on views that list the scopes they accept (`api_key_scopes`, see `core.tenancy`).
Every other view (profile, members, keys themselves, knowledge, websites, voice ...) refuses keys. Scopes:

    agents:read  chat  conversations:read  conversations:write  leads:read  leads:write  analytics:read

`:write` includes `:read` of the same kind. Only a hash of the key is stored, so the full key is shown once, when created.
"""
import hmac

from django.contrib.auth.models import AnonymousUser
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.throttling import SimpleRateThrottle
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import APIKey

SCOPES = ("agents:read", "chat", "conversations:read", "conversations:write", "leads:read", "leads:write", "analytics:read")
KEY_PREFIX = "sk_"
PREFIX_LENGTH = 10
TOUCH_EVERY_SECONDS = 60


def key_allows(key_scopes, needed) -> bool:
    if needed in key_scopes:
        return True
    return needed.endswith(":read") and needed[:-5] + ":write" in key_scopes


def _raw_key(request):
    header = request.META.get("HTTP_X_API_KEY", "").strip()
    if header:
        return header
    parts = request.META.get("HTTP_AUTHORIZATION", "").split()
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].startswith(KEY_PREFIX):
        return parts[1]
    return ""


class JWTOrApiKeyAuthentication(JWTAuthentication):
    """Logged-in people use their token as before; a request carrying an `sk_` key is a key request."""

    def authenticate(self, request):
        raw = _raw_key(request)
        if not raw:
            return super().authenticate(request)
        key = self._find(raw)
        if key is None:
            raise AuthenticationFailed("Invalid API key.")
        now = timezone.now()
        if key.last_used_at is None or (now - key.last_used_at).total_seconds() > TOUCH_EVERY_SECONDS:
            APIKey.objects.filter(pk=key.pk).update(last_used_at=now)  # not on every request: that would be a write per call
        return AnonymousUser(), key  # no person: IsAuthenticated stays false, so only key-aware views let it in

    @staticmethod
    def _find(raw):
        if not raw.startswith(KEY_PREFIX) or len(raw) < PREFIX_LENGTH + 8:
            return None
        digest = APIKey.hash_key(raw)
        for key in APIKey.objects.filter(prefix=raw[:PREFIX_LENGTH], revoked_at__isnull=True).select_related("organization"):
            if hmac.compare_digest(key.key_hash, digest) and key.organization.is_active:
                return key
        return None


class ApiKeyThrottle(SimpleRateThrottle):
    """Each key has its own allowance (`api_key` rate). People using tokens are not affected."""

    scope = "api_key"

    def get_cache_key(self, request, view):
        key = getattr(request, "auth", None)
        return self.cache_format % {"scope": self.scope, "ident": str(key.pk)} if isinstance(key, APIKey) else None
