import logging

from django.http import JsonResponse
from django.views import defaults
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler

from .observability import current_request_id

logger = logging.getLogger(__name__)
SERVER_ERROR = "Something went wrong on our side. Please try again, and quote the request_id if you contact support."


class Conflict(APIException):
    """The request is fine, but the object is in a state that does not allow it (HTTP 409)."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "This action is not allowed in the current state."
    default_code = "conflict"


def api_exception_handler(exc, context):
    """
    DRF's own handling for errors it understands (400, 401, 403, 404 ...). Anything else is a bug or an outage: it is logged
    with its traceback and the request id, and the caller gets a short JSON answer that reveals nothing about the server.
    """
    response = exception_handler(exc, context)
    if response is not None:
        return response
    logger.exception("Unhandled error in %s", getattr(context.get("view"), "__class__", type(None)).__name__)
    return Response({"detail": SERVER_ERROR, "request_id": current_request_id()}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def not_found(request, exception=None):
    """404 for the API is JSON, never an HTML page."""
    if request.path.startswith("/api/"):
        return JsonResponse({"detail": "Not found."}, status=404)
    return defaults.page_not_found(request, exception)


def server_error(request):
    """500 outside DRF (a middleware or URL-level failure)."""
    if request.path.startswith("/api/"):
        return JsonResponse({"detail": SERVER_ERROR, "request_id": current_request_id()}, status=500)
    return defaults.server_error(request)
