"""
Knowing what happened: a reference number on every request, one log line per request, and logs a machine can read.

* Every request gets an id (the caller's `X-Request-ID` if it looks sane, otherwise a new one). It is returned in the
  `X-Request-ID` response header, written on every log line made while the request runs, and included in the JSON of
  an unexpected error, so a customer can quote it and you can find exactly what went wrong.
* `LOG_FORMAT=json` makes every log line one JSON object (for log collectors); the default is readable text.
* Query strings, request bodies, tokens and API keys are never logged.
"""
import contextvars
import json
import logging
import re
import time
import uuid


request_id_var = contextvars.ContextVar("request_id", default="-")
SANE_ID = re.compile(r"^[A-Za-z0-9._\-]{8,64}$")
QUIET_PATHS = ("/api/v1/health/",)  # probes every few seconds would drown the log
access_logger = logging.getLogger("aiplatform.access")


def current_request_id() -> str:
    return request_id_var.get()


class RequestIdFilter(logging.Filter):
    """Puts the running request's id on every log record."""

    def filter(self, record):
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname, "logger": record.name,
            "message": record.getMessage(), "request_id": getattr(record, "request_id", "-"),
        }  # fmt: skip
        entry.update(getattr(record, "access", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def logging_config(level="INFO", fmt="text"):
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {"request_id": {"()": "apps.core.observability.RequestIdFilter"}},
        "formatters": {
            "text": {"format": "%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s"},
            "json": {"()": "apps.core.observability.JsonFormatter"},
        },
        "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["request_id"], "formatter": "json" if fmt == "json" else "text"}},
        "root": {"handlers": ["console"], "level": level},
    }  # fmt: skip


def _who(request):
    """Who made the request, for the log: a person's id, `key:<prefix>` for an API key, or `-`."""
    from apps.accounts.models import APIKey

    auth = getattr(request, "auth", None)
    if isinstance(auth, APIKey):
        return f"key:{auth.prefix}"
    user = getattr(request, "user", None)
    return str(user.pk) if user is not None and getattr(user, "is_authenticated", False) else "-"


class RequestIdMiddleware:
    """Outermost middleware: gives the request its id, times it, and writes the access line."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        supplied = request.META.get("HTTP_X_REQUEST_ID", "")
        rid = supplied if SANE_ID.match(supplied) else uuid.uuid4().hex
        request.request_id = rid
        token = request_id_var.set(rid)
        started = time.monotonic()
        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            if request.path not in QUIET_PATHS:
                ms = round((time.monotonic() - started) * 1000)
                who = _who(request)
                access_logger.log(
                    logging.ERROR if status >= 500 else logging.INFO, "%s %s %s %sms user=%s", request.method, request.path, status, ms, who,
                    extra={"access": {"method": request.method, "path": request.path, "status": status, "duration_ms": ms, "user": who}},
                )  # fmt: skip
            request_id_var.reset(token)
