"""
Deleting old data on a schedule.

    organization setting   config["retention_days"] (7 to 3650, or empty = keep): conversations (with their
                           messages) and agent logs older than that are deleted. Leads are kept: they are the
                           customer's sales records, not chat history; they only lose the link to the chat.
    AGENT_LOG_RETENTION_DAYS / PLATFORM_LOG_RETENTION_DAYS   platform-wide limits for logs (0 = keep forever)
    expired sign-in tokens are flushed.

Run `python manage.py purge_old_data` (or the Celery task `core.purge_old_data`) once a day.
"""
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.utils import timezone

MIN_DAYS, MAX_DAYS = 7, 3650


def retention_days(org):
    """The organization's setting as a valid number of days, or None when it keeps everything."""
    value = (org.config or {}).get("retention_days")
    if isinstance(value, bool) or not isinstance(value, int) or not MIN_DAYS <= value <= MAX_DAYS:
        return None
    return value


def purge_old_data(now=None) -> dict:
    from apps.accounts.models import Organization
    from apps.conversations.models import AgentLog, Conversation
    from apps.core.models import PlatformLog

    now = now or timezone.now()
    done = {"conversations": 0, "agent_logs": 0, "platform_logs": 0}

    for org in Organization.objects.exclude(config__retention_days__isnull=True).exclude(config={}).iterator():
        days = retention_days(org)
        if days is None:
            continue
        cutoff = now - timedelta(days=days)
        done["conversations"] += Conversation.objects.filter(organization=org, started_at__lt=cutoff).delete()[1].get("conversations.Conversation", 0)
        done["agent_logs"] += AgentLog.objects.filter(organization=org, created_at__lt=cutoff).delete()[1].get("conversations.AgentLog", 0)

    if settings.AGENT_LOG_RETENTION_DAYS > 0:
        cutoff = now - timedelta(days=settings.AGENT_LOG_RETENTION_DAYS)
        done["agent_logs"] += AgentLog.objects.filter(created_at__lt=cutoff).delete()[1].get("conversations.AgentLog", 0)
    if settings.PLATFORM_LOG_RETENTION_DAYS > 0:
        cutoff = now - timedelta(days=settings.PLATFORM_LOG_RETENTION_DAYS)
        done["platform_logs"] += PlatformLog.objects.filter(created_at__lt=cutoff).delete()[1].get("core.PlatformLog", 0)

    call_command("flushexpiredtokens", verbosity=0)
    return done
