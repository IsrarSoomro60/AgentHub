"""
Browsers only let a page read an API answer from another site when the server agrees (CORS). For the public widget
routes the agreement is decided per agent: the page's site must be one of the website's allowed domains.
"""
import re

from apps.agents.models import Agent

from .origin import origin_allowed

PUBLIC_PATH = re.compile(r"^/api/v1/public/agents/(?P<key>[A-Za-z0-9_\-]{1,40})/")


def allow_widget_origin(sender, request, **kwargs):
    match = PUBLIC_PATH.match(request.path)
    if not match:
        return False
    agent = Agent.objects.select_related("website").filter(public_key=match["key"]).first()
    return agent is not None and bool(request.headers.get("Origin")) and origin_allowed(agent, request.headers["Origin"])
