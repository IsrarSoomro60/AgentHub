"""Is the business open right now? Uses the website's weekly hours in the website's own time zone."""
from datetime import datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _zone(name):
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _parse(value):
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def is_open(website, now: datetime | None = None) -> bool:
    """
    No hours saved -> open at all times. Otherwise a day that is missing or 'closed' is closed, and a day with
    "09:00-17:00" is open from 09:00 up to (not including) 17:00 in the website's time zone.
    """
    hours = website.business_hours or {}
    if not hours:
        return True
    local = (now or timezone.now()).astimezone(_zone(website.timezone))
    entry = str(hours.get(DAYS[local.weekday()], "closed")).strip().lower()
    if entry == "closed" or "-" not in entry:
        return False
    try:
        start, end = (_parse(part) for part in entry.split("-"))
    except ValueError:
        return False
    return start <= local.time().replace(second=0, microsecond=0) < end
