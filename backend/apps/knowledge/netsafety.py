"""
SSRF protection. The server fetches URLs that users type in, so it must never be tricked into calling internal
services (localhost, private networks, cloud metadata at 169.254.169.254, ...).

Known limit: DNS is resolved here and again by the HTTP client, so a hostile DNS server could change its answer in
between (DNS rebinding). For stronger isolation run the crawler worker in a network without access to internal hosts.
"""
import ipaddress
import socket
from urllib.parse import urlparse

from django.conf import settings

ALLOWED_PORTS = {None, 80, 443}


class UnsafeURLError(ValueError):
    """The URL is malformed or points somewhere the server must not connect to."""


def _check_ip(ip_text: str):
    ip = ipaddress.ip_address(ip_text)
    if getattr(ip, "ipv4_mapped", None):  # ::ffff:127.0.0.1
        ip = ip.ipv4_mapped
    if not ip.is_global:  # private, loopback, link-local, CGNAT, reserved, multicast ...
        raise UnsafeURLError("This address is not allowed (private or internal network).")


def check_url(url: str, resolve: bool = True) -> str:
    """Validate a URL. `resolve=False` skips the DNS lookup (used for quick checks at input time)."""
    try:
        parsed = urlparse(url.strip())
        port = parsed.port
    except ValueError:
        raise UnsafeURLError("This is not a valid URL.")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsafeURLError("Only http:// and https:// URLs are allowed.")
    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs with a username or password are not allowed.")

    if settings.KNOWLEDGE_ALLOW_PRIVATE_URLS:
        return url

    if port not in ALLOWED_PORTS:
        raise UnsafeURLError("Only the standard web ports (80 and 443) are allowed.")

    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise UnsafeURLError("This address is not allowed (private or internal network).")

    try:  # host is an IP literal
        _check_ip(host)
        return url
    except UnsafeURLError:
        raise
    except ValueError:
        pass  # a normal hostname

    if resolve:
        try:
            infos = socket.getaddrinfo(host, port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        except socket.gaierror:
            raise UnsafeURLError("The website address could not be found.")
        for info in infos:
            _check_ip(info[4][0])
    return url
