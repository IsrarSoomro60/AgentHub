"""
Reading the reporting period from a request.

    ?range=today | 7d | 30d | 90d      the last N days, today included (UTC days)
    ?date_from=2026-10-01&date_to=2026-10-24     a custom period (whole days, UTC)

With neither, the period is the last 7 days. A custom period may not be longer than MAX_DAYS.
All days are UTC days; the dashboard can show them in the viewer's own time zone.
"""
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone as dt_timezone

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.filters import choice_param, date_param

PRESETS = {"today": 1, "7d": 7, "30d": 30, "90d": 90}
DEFAULT_PRESET = "7d"
MAX_DAYS = 366


@dataclass(frozen=True)
class Period:
    start: datetime  # first moment of the first day (inclusive)
    end: datetime  # first moment AFTER the last day (exclusive)

    @property
    def days(self) -> int:
        return (self.end - self.start).days

    def previous(self) -> "Period":
        """The period of the same length right before this one (for 'compared with before')."""
        return Period(self.start - (self.end - self.start), self.start)

    def day_list(self):
        return [(self.start + timedelta(days=i)).date() for i in range(self.days)]

    @property
    def last_day(self):
        return (self.end - timedelta(days=1)).date()


def _midnight(day) -> datetime:
    return datetime.combine(day, time.min, tzinfo=dt_timezone.utc)


def resolve(request, now=None) -> Period:
    now = now or timezone.now()
    today = now.astimezone(dt_timezone.utc).date()
    preset = choice_param(request, "range", tuple(PRESETS))
    start, end = date_param(request, "date_from"), date_param(request, "date_to")
    if preset and (start or end):
        raise ValidationError({"range": "Use either range or date_from/date_to, not both."})
    if preset or not (start or end):
        days = PRESETS[preset or DEFAULT_PRESET]
        return Period(_midnight(today - timedelta(days=days - 1)), _midnight(today + timedelta(days=1)))

    first = start.astimezone(dt_timezone.utc).date() if start else None
    last = end.astimezone(dt_timezone.utc).date() if end else today
    if first is None:
        first = last - timedelta(days=6)
    if first > last:
        raise ValidationError({"date_from": "date_from must not be after date_to."})
    if (last - first).days + 1 > MAX_DAYS:
        raise ValidationError({"date_from": f"A period can be at most {MAX_DAYS} days."})
    return Period(_midnight(first), _midnight(last + timedelta(days=1)))
