"""Which websites may show an agent's widget: the website's `allowed_domains` (a domain also allows its subdomains)."""
from urllib.parse import urlparse


def origin_allowed(agent, origin: str) -> bool:
    """
    No Origin header means the caller is not a browser page (curl, a server): nothing to check here, the rate limits
    apply to it. An empty allow-list means the customer has not restricted the widget.
    """
    if not origin:
        return True
    allowed = agent.website.allowed_domains
    if not allowed:
        return True
    host = (urlparse(origin).hostname or "").lower()
    return bool(host) and any(host == d or host.endswith("." + d) for d in allowed)
