import logging
import uuid

from django.core.cache import cache
from django.db import connection
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

logger = logging.getLogger(__name__)


def _database_ok() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Health check: the database is not reachable")
        return False


def _cache_ok() -> bool:
    """The cache holds the rate-limit counters, so a dead one is an outage for the abuse protection."""
    key = f"health:{uuid.uuid4().hex}"
    try:
        cache.set(key, "1", 10)
        ok = cache.get(key) == "1"
        cache.delete(key)
        return ok
    except Exception:  # noqa: BLE001
        logger.exception("Health check: the cache is not reachable")
        return False


@extend_schema(responses={200: OpenApiResponse(description="status ok, database ok, cache ok"), 503: OpenApiResponse(description="something is down")})
@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    """Liveness/readiness probe. Checks the database and the cache; says only ok or error, never why (the log has the reason)."""
    db, cached = _database_ok(), _cache_ok()
    healthy = db and cached
    return Response(
        {"status": "ok" if healthy else "degraded", "database": "ok" if db else "error", "cache": "ok" if cached else "error"},
        status=200 if healthy else 503,
    )  # fmt: skip
