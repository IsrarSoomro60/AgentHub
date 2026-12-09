"""
The numbers behind the analytics pages. Everything is computed from the organization's own conversations, messages and
leads, in the database, for one Period and optional filters (agent, channel).

Definitions
    conversation   one chat or one call that STARTED in the period
    answered       an assistant reply produced by the model (not a fixed rule reply) without any error
    unanswered     an answered reply that found nothing in the knowledge base (no sources), e.g. "I don't have that information"
    resolved       outcome resolved, lead_captured or completed (a finished call)
    resolution     resolved conversations / conversations that have an outcome
    handoff        conversations that asked for a person (chat handoff or call transfer)
"""
import re
import uuid
from collections import Counter
from datetime import datetime, time, timedelta, timezone as dt_timezone

from django.db.models import Avg, Count, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import TruncDate

from apps.conversations.models import Conversation, Lead, Message

from .ranges import Period

RESOLVED = ("resolved", "lead_captured", "completed")
HANDED = Q(handoff_requested=True) | Q(outcome__in=("handoff", "transferred"))
QUESTION_SCAN_LIMIT = 5000


def _midnight_of(moment):
    day = moment.astimezone(dt_timezone.utc).date()
    return datetime.combine(day, time.min, tzinfo=dt_timezone.utc)  # newest answered questions looked at when grouping


def conversations(org, period, agent=None, channel=None):
    qs = Conversation.objects.filter(organization=org, started_at__gte=period.start, started_at__lt=period.end)
    if agent:
        qs = qs.filter(agent_id=agent)
    if channel:
        qs = qs.filter(channel=channel)
    return qs


def leads(org, period, agent=None, channel=None):
    qs = Lead.objects.filter(organization=org, created_at__gte=period.start, created_at__lt=period.end)
    if agent:
        qs = qs.filter(agent_id=agent)
    if channel:
        qs = qs.filter(conversation__channel=channel)  # hand-added leads belong to no channel
    return qs


def answers(org, period, agent=None, channel=None):
    """Replies written by the model in the period's conversations, each with the question it answered."""
    asked = Message.objects.filter(conversation=OuterRef("conversation"), role=Message.Role.USER, created_at__lte=OuterRef("created_at")).order_by("-created_at")
    convs = conversations(org, period, agent, channel).values("pk")
    return (
        Message.objects.filter(organization=org, conversation__in=convs, role=Message.Role.ASSISTANT, error="")
        .exclude(model__startswith="rule:")
        .annotate(question=Subquery(asked.values("content")[:1]))
    )


def _rate(part, whole):
    return round(part / whole, 4) if whole else None


def _totals(org, period, agent, channel):
    convs = conversations(org, period, agent, channel)
    c = convs.aggregate(
        conversations=Count("pk"),
        handoffs=Count("pk", filter=HANDED),
        with_outcome=Count("pk", filter=~Q(outcome="")),
        resolved=Count("pk", filter=Q(outcome__in=RESOLVED)),
        avg_duration=Avg("duration_seconds", filter=Q(duration_seconds__gt=0)),
        unique_users=Count("visitor_id", filter=~Q(visitor_id=""), distinct=True),
        calls=Count("pk", filter=Q(channel=Conversation.Channel.VOICE)),
        call_seconds=Sum("duration_seconds", filter=Q(channel=Conversation.Channel.VOICE)),
        avg_call=Avg("duration_seconds", filter=Q(channel=Conversation.Channel.VOICE, duration_seconds__gt=0)),
        rated=Count("rating"),
        avg_rating=Avg("rating"),
    )
    lead_conversations = convs.filter(leads__isnull=False).distinct().count()
    lead_count = leads(org, period, agent, channel).count()
    ans = answers(org, period, agent, channel).aggregate(
        answered=Count("pk"),
        unanswered=Count("pk", filter=Q(sources=[])),
        tokens=Sum(F("prompt_tokens") + F("completion_tokens")),
        avg_response_ms=Avg("latency_ms"),
    )
    user_messages = Message.objects.filter(
        organization=org, role=Message.Role.USER, conversation__in=convs.values("pk")
    ).count()
    n = c["conversations"]
    return {
        "conversations": n,
        "messages_from_visitors": user_messages,
        "average_messages_per_conversation": round(user_messages / n, 2) if n else 0,
        "average_duration_seconds": round(c["avg_duration"]) if c["avg_duration"] is not None else None,
        "unique_users": c["unique_users"],
        "calls": c["calls"],
        "total_call_seconds": c["call_seconds"] or 0,
        "average_call_seconds": round(c["avg_call"]) if c["avg_call"] is not None else None,
        "leads": lead_count,
        "conversion_events": lead_conversations,
        "lead_conversion_rate": _rate(lead_conversations, n),
        "handoffs": c["handoffs"],
        "handoff_rate": _rate(c["handoffs"], n),
        "resolution_rate": _rate(c["resolved"], c["with_outcome"]),
        "rated_conversations": c["rated"],
        "average_rating": round(c["avg_rating"], 2) if c["avg_rating"] is not None else None,
        "answered_questions": ans["answered"],
        "unanswered_questions": ans["unanswered"],
        "unanswered_rate": _rate(ans["unanswered"], ans["answered"]),
        "tokens_used": ans["tokens"] or 0,
        "average_response_ms": round(ans["avg_response_ms"]) if ans["avg_response_ms"] is not None else None,
    }


def overview(org, period, agent=None, channel=None):
    totals = _totals(org, period, agent, channel)
    before = _totals(org, period.previous(), agent, channel)
    convs = conversations(org, period, agent, channel)
    return {
        "period": {"from": period.start.date().isoformat(), "to": period.last_day.isoformat(), "days": period.days},
        "totals": totals,
        "previous": {k: before[k] for k in ("conversations", "leads", "handoffs", "average_rating")},
        "outcomes": {row["outcome"] or "in_progress": row["n"] for row in convs.values("outcome").annotate(n=Count("pk")).order_by("-n")},
        "channels": {row["channel"]: row["n"] for row in convs.values("channel").annotate(n=Count("pk")).order_by("-n")},
        "ratings": {str(r): n for r, n in sorted(convs.exclude(rating=None).values_list("rating").annotate(n=Count("pk")))},
    }


def timeseries(org, period, agent=None, channel=None):
    """One row per day (zero-filled) so a chart never has holes."""
    rows = {day: {"date": day.isoformat(), "conversations": 0, "calls": 0, "messages": 0, "leads": 0, "handoffs": 0} for day in period.day_list()}
    convs = conversations(org, period, agent, channel)
    for row in convs.annotate(day=TruncDate("started_at")).values("day").annotate(n=Count("pk"), h=Count("pk", filter=HANDED), v=Count("pk", filter=Q(channel=Conversation.Channel.VOICE))):
        rows[row["day"]].update(conversations=row["n"], handoffs=row["h"], calls=row["v"])
    messages = Message.objects.filter(organization=org, role=Message.Role.USER, conversation__in=convs.values("pk"))
    for row in messages.annotate(day=TruncDate("created_at")).values("day").annotate(n=Count("pk")):
        if row["day"] in rows:  # a chat that started on the last day and ran past midnight
            rows[row["day"]]["messages"] = row["n"]
    for row in leads(org, period, agent, channel).annotate(day=TruncDate("created_at")).values("day").annotate(n=Count("pk")):
        rows[row["day"]]["leads"] = row["n"]
    return list(rows.values())


_WORDS = re.compile(r"[^\w\s]", re.UNICODE)


def normalize(text):
    return " ".join(_WORDS.sub(" ", text.lower()).split())


def questions(org, period, kind, limit, agent=None, channel=None):
    """Most asked questions (kind 'top') or the ones the knowledge base could not answer (kind 'unanswered')."""
    qs = answers(org, period, agent, channel)
    if kind == "unanswered":
        qs = qs.filter(sources=[])
    rows = qs.exclude(question=None).order_by("-created_at").values_list("question", "created_at", "conversation__agent__name")[:QUESTION_SCAN_LIMIT]
    counts, shown, last, agents = Counter(), {}, {}, {}
    for text, when, agent_name in rows:
        key = normalize(text)
        if not key:
            continue
        counts[key] += 1
        shown.setdefault(key, " ".join(text.split())[:300])  # newest wording
        last.setdefault(key, when)
        agents.setdefault(key, set()).add(agent_name)
    ranked = sorted(counts, key=lambda k: (-counts[k], -last[k].timestamp()))
    return [
        {"question": shown[k], "count": counts[k], "last_asked": last[k].isoformat(), "agents": sorted(agents[k])}
        for k in ranked[:limit]
    ]


def by_agent(org, period, channel=None):
    out = []
    for row in (
        conversations(org, period, None, channel)
        .values("agent_id", "agent__name")
        .annotate(
            conversations=Count("pk"), handoffs=Count("pk", filter=HANDED), avg_rating=Avg("rating"), rated=Count("rating"),
            resolved=Count("pk", filter=Q(outcome__in=RESOLVED)), with_outcome=Count("pk", filter=~Q(outcome="")),
        )
        .order_by("-conversations", "agent__name")
    ):  # fmt: skip
        out.append({
            "agent": str(row["agent_id"]), "agent_name": row["agent__name"], "conversations": row["conversations"], "handoffs": row["handoffs"],
            "resolution_rate": _rate(row["resolved"], row["with_outcome"]),
            "average_rating": round(row["avg_rating"], 2) if row["avg_rating"] is not None else None, "rated_conversations": row["rated"],
        })  # fmt: skip
    lead_counts = dict(leads(org, period, None, channel).values_list("agent_id").annotate(n=Count("pk")))
    unanswered = dict(answers(org, period, None, channel).filter(sources=[]).values_list("conversation__agent_id").annotate(n=Count("pk")))
    answered = dict(answers(org, period, None, channel).values_list("conversation__agent_id").annotate(n=Count("pk")))
    for item in out:
        pk = uuid.UUID(item["agent"])
        item["leads"] = lead_counts.get(pk, 0)
        item["unanswered_rate"] = _rate(unanswered.get(pk, 0), answered.get(pk, 0))
    return out


def recent_conversations(org, limit):
    """The newest conversations, annotated like the conversation list so the same serializer can show them."""
    first = Message.objects.filter(conversation=OuterRef("pk"), role=Message.Role.USER, error="").order_by("created_at").values("content")[:1]
    return (
        Conversation.objects.filter(organization=org)
        .select_related("agent")
        .annotate(message_count=Count("messages", distinct=True), lead_count=Count("leads", distinct=True), first_question=Subquery(first))
        .order_by("-started_at")[:limit]
    )


def dashboard(org, now, recent=10):
    """The numbers for the dashboard's front page: agents, all-time totals, today, this month's AI usage."""
    from apps.agents.models import Agent

    today = Period(_midnight_of(now), _midnight_of(now) + timedelta(days=1))
    month_start = _midnight_of(now).replace(day=1)
    agents = Agent.objects.filter(organization=org)
    by_status = {s: 0 for s, _ in Agent.Status.choices}
    by_status.update(dict(agents.values_list("status").annotate(n=Count("pk"))))
    by_type = {t: 0 for t, _ in Agent.AgentType.choices}
    by_type.update(dict(agents.values_list("agent_type").annotate(n=Count("pk"))))
    convs = Conversation.objects.filter(organization=org)
    usage = Message.objects.filter(organization=org, role=Message.Role.ASSISTANT, created_at__gte=month_start).aggregate(
        replies=Count("pk"), tokens=Sum(F("prompt_tokens") + F("completion_tokens"))
    )
    return {
        "agents": {"total": agents.count(), "active": by_status[Agent.Status.PUBLISHED], "by_status": by_status, "by_type": by_type},
        "totals": {
            "conversations": convs.count(),
            "calls": convs.filter(channel=Conversation.Channel.VOICE).count(),
            "leads": Lead.objects.filter(organization=org).count(),
            "handoffs": convs.filter(HANDED).count(),
        },
        "today": {
            "conversations": conversations(org, today).count(),
            "leads": leads(org, today).count(),
        },
        "usage": {"month_start": month_start.date().isoformat(), "ai_replies": usage["replies"], "tokens": usage["tokens"] or 0},
        "recent_conversations": list(recent_conversations(org, recent)),
    }
