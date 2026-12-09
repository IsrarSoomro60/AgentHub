"""
Deleting an account or an organization for good.

* `blockers(user)`: organizations where the user is the only owner but other people still belong. They must hand
  over ownership (or remove the others) first, otherwise those people would be left with a company nobody owns.
* `delete_account(user)`: leaves organizations that have another owner, deletes organizations the user is the
  only member of (with everything in them), then deletes the user.
* `delete_organization(org)`: removes the organization and, by cascade, all of its websites, agents, knowledge,
  conversations, leads, logs and keys.

Both write a line to the platform log first (ids and names only, never message text).
"""
from django.db import transaction

from apps.core.models import PlatformLog

from .models import Membership, Organization


def blockers(user):
    out = []
    for m in user.memberships.filter(role=Membership.Role.OWNER).select_related("organization"):
        others = Membership.objects.filter(organization=m.organization).exclude(user=user)
        if others.exists() and not others.filter(role=Membership.Role.OWNER).exists():
            out.append(m.organization)
    return out


def _log(message, **context):
    PlatformLog.objects.create(level=PlatformLog.Level.INFO, source="account_deletion", message=message, context=context)


def delete_organization(org: Organization, by_user=None):
    with transaction.atomic():
        _log("organization deleted", organization_id=str(org.pk), name=org.name, by=str(getattr(by_user, "pk", "")))
        org.delete()


def delete_account(user):
    """Caller has already checked `blockers(user)` is empty and confirmed the password."""
    with transaction.atomic():
        removed = []
        for m in list(user.memberships.select_related("organization")):
            if not Membership.objects.filter(organization=m.organization).exclude(user=user).exists():
                removed.append(m.organization.name)
                delete_organization(m.organization, by_user=user)
        _log("account deleted", user_id=str(user.pk), organizations_deleted=removed)
        user.delete()
