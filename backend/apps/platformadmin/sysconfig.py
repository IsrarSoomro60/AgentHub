"""
Platform-wide settings that platform admins can change while the system runs (no redeploy).

Only the settings below exist, and each one is actually used somewhere:

    signups_enabled     False closes registration (existing users are not affected)
    default_plan_code   the plan new organizations start on; must be an active plan

A setting never stored has its default. Values are validated here, so the database can only hold valid ones.
"""
from dataclasses import dataclass

from .models import SystemSetting


@dataclass(frozen=True)
class Definition:
    kind: str  # "bool" or "plan"
    default: object
    description: str


DEFINITIONS = {
    "signups_enabled": Definition("bool", True, "Let new people register. Turn off to close registration; existing accounts keep working."),
    "default_plan_code": Definition("plan", "free", "The plan new organizations start on (must be an active plan)."),
}


class InvalidSetting(ValueError):
    pass


def validate(key, value):
    """The cleaned value for a setting, or InvalidSetting with a message for the admin."""
    definition = DEFINITIONS.get(key)
    if definition is None:
        raise InvalidSetting(f"Unknown setting. Choose from: {', '.join(DEFINITIONS)}.")
    if definition.kind == "bool":
        if not isinstance(value, bool):
            raise InvalidSetting("Must be true or false.")
        return value
    from apps.accounts.models import Plan

    if not isinstance(value, str) or not Plan.objects.filter(code=value, is_active=True).exists():
        raise InvalidSetting("Must be the code of an active plan.")
    return value


def get(key):
    definition = DEFINITIONS[key]
    row = SystemSetting.objects.filter(key=key).first()
    return definition.default if row is None else row.value


def set_value(key, value, user=None):
    value = validate(key, value)
    SystemSetting.objects.update_or_create(key=key, defaults={"value": value, "updated_by": user})
    return value


def all_settings():
    stored = {r.key: r for r in SystemSetting.objects.all()}
    return [
        {
            "key": key, "type": d.kind, "description": d.description, "default": d.default,
            "value": stored[key].value if key in stored else d.default,
            "updated_at": stored[key].updated_at if key in stored else None,
        }
        for key, d in DEFINITIONS.items()
    ]  # fmt: skip
