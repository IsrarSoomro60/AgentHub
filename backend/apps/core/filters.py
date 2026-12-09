import uuid

from rest_framework.exceptions import ValidationError


def uuid_param(request, name):
    """Read an optional ?name=<uuid> query parameter. A malformed id is a 400, not a server error."""
    value = request.query_params.get(name)
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ValidationError({name: "Must be a valid id."})


def choice_param(request, name, choices):
    """Optional ?name=<one of choices>. Anything else is a 400 that lists what is allowed."""
    value = request.query_params.get(name)
    if not value:
        return None
    if value not in choices:
        raise ValidationError({name: f"Choose one of: {', '.join(choices)}."})
    return value


def bool_param(request, name):
    """Optional ?name=true|false (also 1/0, yes/no). Returns True, False or None when absent."""
    value = request.query_params.get(name)
    if value is None or value == "":
        return None
    lowered = value.strip().lower()
    if lowered in ("1", "true", "yes"):
        return True
    if lowered in ("0", "false", "no"):
        return False
    raise ValidationError({name: "Must be true or false."})


def int_param(request, name, low, high):
    value = request.query_params.get(name)
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except ValueError:
        raise ValidationError({name: "Must be a whole number."})
    if not low <= number <= high:
        raise ValidationError({name: f"Must be between {low} and {high}."})
    return number


def date_param(request, name, *, end_of_day=False):
    """
    Optional ?name=2026-10-24 or a full ISO date-time (UTC unless it says otherwise). A plain date means the start of
    that day, or its very end when `end_of_day` is set, so `date_to=2026-10-24` includes the whole day.
    """
    from datetime import datetime, time, timedelta, timezone as dt_timezone

    value = request.query_params.get(name)
    if not value:
        return None
    value = value.strip()
    try:
        if len(value) == 10:
            day = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=dt_timezone.utc)
            return day + timedelta(days=1) - timedelta(microseconds=1) if end_of_day else datetime.combine(day.date(), time.min, tzinfo=dt_timezone.utc)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError({name: "Use a date like 2026-10-24 or a date and time like 2026-10-24T09:30:00Z."})
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_timezone.utc)
