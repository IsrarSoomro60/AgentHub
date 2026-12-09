"""
Plan limits and usage.

A plan's `limits` (see Plan) may contain: agents, websites, messages_per_month, voice_minutes. A missing limit, or an
organization without a plan, means unlimited. Usage is always reported; it is only ENFORCED when the setting
PLAN_LIMITS_ENFORCED is on (off by default, so a new account is never blocked while billing does not exist yet).

    agents / websites      what exists now (archived agents do not count)
    messages_per_month     visitor messages since the 1st of the month (UTC); counted at most once a minute, so
                           the limit is soft: a few extra messages can slip through right at the edge
    voice_minutes          minutes of calls started since the 1st of the month
"""
from datetime import datetime, time, timezone as dt_timezone

from django.conf import settings
from django.core.cache import cache
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import APIException

KEYS = ("agents", "websites", "messages_per_month", "voice_minutes")
LABELS = {"agents": "Agents", "websites": "Websites", "messages_per_month": "Messages this month", "voice_minutes": "Voice minutes this month"}
NEAR = 0.8
MESSAGE_COUNT_TTL = 60


class PlanLimitReached(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


class PlanLimitError(APIException):
    """402: the request is fine, but the organization's plan does not allow more of this."""

    status_code = 402
    default_code = "plan_limit"
    default_detail = "Your plan does not allow this. Upgrade to continue."


def month_start(now=None):
    day = (now or timezone.now()).astimezone(dt_timezone.utc).date().replace(day=1)
    return datetime.combine(day, time.min, tzinfo=dt_timezone.utc)


def limits(org) -> dict:
    return dict(org.plan.limits or {}) if org.plan_id else {}


def _count_agents(org):
    from apps.agents.models import Agent

    return Agent.objects.filter(organization=org).exclude(status=Agent.Status.ARCHIVED).count()


def _count_websites(org):
    from apps.websites.models import Website

    return Website.objects.filter(organization=org).count()


def _count_messages(org, start):
    from apps.conversations.models import Message

    return Message.objects.filter(organization=org, role=Message.Role.USER, created_at__gte=start).count()


def _voice_minutes(org, start):
    from apps.conversations.models import Conversation

    seconds = Conversation.objects.filter(organization=org, channel=Conversation.Channel.VOICE, started_at__gte=start).aggregate(s=Sum("duration_seconds"))["s"]
    return (seconds or 0) / 60


def usage(org, now=None) -> dict:
    start = month_start(now)
    return {
        "agents": _count_agents(org), "websites": _count_websites(org),
        "messages_per_month": _count_messages(org, start), "voice_minutes": round(_voice_minutes(org, start), 1),
    }  # fmt: skip


def report(org, now=None) -> dict:
    used, caps = usage(org, now), limits(org)
    items = []
    for key in KEYS:
        cap = caps.get(key)
        has_cap = isinstance(cap, (int, float)) and not isinstance(cap, bool)
        ratio = used[key] / cap if has_cap and cap > 0 else (1.0 if has_cap else None)
        items.append({
            "key": key, "label": LABELS[key], "limit": cap if has_cap else None, "used": used[key],
            "remaining": max(cap - used[key], 0) if has_cap else None,
            "percent": round(min(ratio, 1.0) * 100, 1) if ratio is not None else None,
            "status": "unlimited" if not has_cap else "reached" if used[key] >= cap else "near" if ratio >= NEAR else "ok",
        })  # fmt: skip
    plan = org.plan if org.plan_id else None
    return {
        "plan": {"code": plan.code, "name": plan.name, "price_monthly": str(plan.price_monthly)} if plan else None,
        "enforced": bool(settings.PLAN_LIMITS_ENFORCED), "month_start": month_start(now).date().isoformat(), "items": items,
    }  # fmt: skip


def _cap(org, key):
    if not settings.PLAN_LIMITS_ENFORCED:
        return None
    cap = limits(org).get(key)
    return cap if isinstance(cap, (int, float)) and not isinstance(cap, bool) else None


def check_agents(org):
    cap = _cap(org, "agents")
    if cap is not None and _count_agents(org) >= cap:
        raise PlanLimitError(f"Your plan allows {cap} agents. Archive one or upgrade your plan.")


def check_websites(org):
    cap = _cap(org, "websites")
    if cap is not None and _count_websites(org) >= cap:
        raise PlanLimitError(f"Your plan allows {cap} websites. Delete one or upgrade your plan.")


def check_messages(org):
    cap = _cap(org, "messages_per_month")
    if cap is None:
        return
    start = month_start()
    cache_key = f"plan-messages:{org.pk}:{start:%Y%m}"
    used = cache.get(cache_key)
    if used is None:
        used = _count_messages(org, start)
        cache.set(cache_key, used, MESSAGE_COUNT_TTL)
    if used >= cap:
        raise PlanLimitReached("This assistant has reached its monthly message limit. Please try again later.")


def check_voice(org):
    cap = _cap(org, "voice_minutes")
    if cap is not None and _voice_minutes(org, month_start()) >= cap:
        raise PlanLimitReached("Voice calls are not available right now (monthly call limit reached).")
