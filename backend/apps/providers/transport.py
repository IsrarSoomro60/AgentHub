"""One shared way to call a provider's HTTP API: timeouts, retries, safe error messages, no leaked secrets."""
import re
import time

import requests
from django.conf import settings

from .base import ProviderError

RETRY_STATUSES = {429, 500, 502, 503, 504}
# provider error text sometimes echoes part of the key ("Incorrect API key provided: sk-abc***")
KEY_LIKE = re.compile(r"(sk-[A-Za-z0-9_\-*.]{4,}|AIza[0-9A-Za-z_\-*.]{6,}|Bearer\s+\S+)")


def redact(text: str, secrets=()) -> str:
    for secret in secrets:
        if secret and len(secret) >= 6:
            text = text.replace(secret, "[redacted]")
    return KEY_LIKE.sub("[redacted]", text)


def _error_detail(resp, secrets) -> str:
    try:
        data = resp.json()
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    err = data.get("error")
    if isinstance(err, dict):
        message = err.get("message") or ""
    elif isinstance(err, str):
        message = err
    else:
        message = ""
    if not message:  # other styles: {"detail": {"message": "..."}}, {"detail": "..."}, {"message": "..."}, {"err_msg": "..."}
        detail = data.get("detail")
        message = (detail.get("message") if isinstance(detail, dict) else detail) or data.get("message") or data.get("err_msg") or ""
    return redact(str(message)[:300], secrets)


def _friendly(provider: str, status: int, detail: str) -> str:
    if status in (401, 403):
        return f"{provider} rejected the API key. Check the key that is configured on the server."
    if status == 404:
        return f"{provider} could not find that model. Check the model name."
    if status == 429:
        return f"{provider} rate limit or quota reached. Try again in a moment."
    if status >= 500:
        return f"{provider} is having problems right now (HTTP {status}). Try again in a moment."
    return f"{provider} rejected the request: {detail}" if detail else f"{provider} rejected the request (HTTP {status})."


def _call(send, *, provider, secrets=(), timeout=None, retries=2):
    """
    Run `send(timeout)` (which performs one HTTP request) with retries and safe errors; return the successful response.

    Rate limits (429), provider outages (5xx) and connection failures are retried with a short back-off. A read
    timeout is not retried: the person is waiting for an answer and a second 60 s wait would be worse.
    """
    timeout = timeout or settings.AI_REQUEST_TIMEOUT
    last = None
    for attempt in range(retries + 1):
        try:
            resp = send((10, timeout))
        except requests.Timeout:
            raise ProviderError(f"{provider} took too long to answer.", retryable=True)
        except requests.RequestException as exc:
            last = ProviderError(f"Could not reach {provider} ({type(exc).__name__}).", retryable=True)
        else:
            if resp.status_code < 300:
                return resp
            detail = _error_detail(resp, secrets)
            last = ProviderError(
                _friendly(provider, resp.status_code, detail),
                status_code=resp.status_code,
                retryable=resp.status_code in RETRY_STATUSES,
                detail=detail,
            )
            if resp.status_code not in RETRY_STATUSES:
                raise last
        if attempt < retries:
            time.sleep(settings.AI_RETRY_BACKOFF * (2**attempt))
    raise last


def _json_body(resp, provider) -> dict:
    try:
        data = resp.json()
    except ValueError:
        raise ProviderError(f"{provider} sent an unreadable answer.")
    if not isinstance(data, dict):
        raise ProviderError(f"{provider} sent an unreadable answer.")
    return data


def post_json(url, *, headers, payload, provider, secrets=(), timeout=None, retries=2) -> dict:
    """POST JSON and return the parsed JSON answer."""
    resp = _call(
        lambda t: requests.post(url, headers=headers, json=payload, timeout=t),
        provider=provider, secrets=secrets, timeout=timeout, retries=retries,
    )  # fmt: skip
    return _json_body(resp, provider)


def post_json_for_bytes(url, *, headers, payload, provider, secrets=(), timeout=None, retries=2):
    """POST JSON and return the raw answer (used by text-to-speech): the response object, status already checked."""
    return _call(
        lambda t: requests.post(url, headers=headers, json=payload, timeout=t),
        provider=provider, secrets=secrets, timeout=timeout, retries=retries,
    )  # fmt: skip


def post_data(url, *, headers, provider, data=None, files=None, form=None, params=None, secrets=(), timeout=None, retries=2, expect="json"):
    """
    POST raw bytes (`data`), a multipart upload (`files` + `form`) or a text body, with optional query `params`.
    `expect="json"` returns the parsed answer; `expect="response"` returns the response object (for audio answers).
    """
    resp = _call(
        lambda t: requests.post(url, headers=headers, data=data if files is None else form, files=files, params=params, timeout=t),
        provider=provider, secrets=secrets, timeout=timeout, retries=retries,
    )  # fmt: skip
    return _json_body(resp, provider) if expect == "json" else resp


def get_json(url, *, headers, provider, secrets=(), timeout=None, retries=2) -> dict:
    resp = _call(
        lambda t: requests.get(url, headers=headers, timeout=t),
        provider=provider, secrets=secrets, timeout=timeout, retries=retries,
    )  # fmt: skip
    return _json_body(resp, provider)
