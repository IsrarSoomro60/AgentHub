"""
Tenant isolation.

* DRF authenticates inside the view, so the active organization is resolved by the `HasOrgRole`
  permission once the user is known (not by Django middleware).
* The active organization is chosen with the `X-Organization` header (org id or slug). If the
  header is missing and the user belongs to exactly one organization, that one is used.
* A user can only ever act inside an organization they have a Membership in.
* Tenant-owned ViewSets must use `TenantModelViewSet` / `TenantViewSetMixin`, which filter every
  query by `request.organization` and force it on create.
"""
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.viewsets import ModelViewSet

from types import SimpleNamespace

from apps.accounts.models import APIKey, Membership

ORG_HEADER = "HTTP_X_ORGANIZATION"
ROLE_RANK = {
    Membership.Role.VIEWER: 1,
    Membership.Role.MEMBER: 2,
    Membership.Role.ADMIN: 3,
    Membership.Role.OWNER: 4,
}


def resolve_membership(request):
    """Return the Membership for the request's active organization (cached on the request)."""
    cached = getattr(request, "_membership", None)
    if cached is not None:
        return cached

    user = request.user
    if not user or not user.is_authenticated:
        return None

    memberships = Membership.objects.filter(user=user, organization__is_active=True).select_related("organization")
    ref = request.META.get(ORG_HEADER, "").strip()
    membership = None
    if ref:
        # filter by id only when it parses as a UUID, otherwise by slug
        import uuid

        try:
            membership = memberships.filter(organization_id=uuid.UUID(ref)).first()
        except ValueError:
            membership = memberships.filter(organization__slug=ref).first()
        if membership is None:
            raise PermissionDenied("You are not a member of this organization.")
    else:
        found = list(memberships[:2])
        if len(found) == 1:
            membership = found[0]
        elif len(found) > 1:
            raise ValidationError({"detail": "Multiple organizations: send the X-Organization header."})

    request._membership = membership
    return membership


class HasOrgRole(permissions.BasePermission):
    """
    Requires authentication + membership in the active organization.
    Set `required_role` on the view (default: viewer for reads, member for writes).
    """

    message = "You do not have permission to perform this action in this organization."

    def has_permission(self, request, view):
        key = getattr(request, "auth", None)
        if isinstance(key, APIKey):
            return self._key_allowed(request, view, key)
        if not (request.user and request.user.is_authenticated):
            return False
        membership = resolve_membership(request)
        if membership is None:
            return False
        request.organization = membership.organization
        request.membership = membership

        required = getattr(view, "required_role", None)
        if required is None:
            required = (
                Membership.Role.VIEWER if request.method in permissions.SAFE_METHODS else Membership.Role.MEMBER
            )
        return ROLE_RANK[membership.role] >= ROLE_RANK[required]


    @staticmethod
    def _key_allowed(request, view, key):
        """
        An API key acts as a member of its organization, but only where the view says which scope it needs
        (`api_key_scopes = {action or HTTP method: scope}`). A view without that list refuses keys.
        """
        from apps.accounts.apikeys import key_allows

        scopes = getattr(view, "api_key_scopes", None) or {}
        needed = scopes.get(getattr(view, "action", None)) or scopes.get(request.method)
        if not needed or not key_allows(key.scopes or [], needed) or not key.organization.is_active:
            return False
        request.organization = key.organization
        request.membership = SimpleNamespace(role=Membership.Role.MEMBER, organization=key.organization, user=None)
        required = getattr(view, "required_role", None)
        if required is None:
            required = Membership.Role.VIEWER if request.method in permissions.SAFE_METHODS else Membership.Role.MEMBER
        return ROLE_RANK[Membership.Role.MEMBER] >= ROLE_RANK[required]


def actor_label(request) -> str:
    """Who did it, for logs: the person's id, or `key:<prefix>` for an API key."""
    key = getattr(request, "auth", None)
    return f"key:{key.prefix}" if isinstance(key, APIKey) else str(request.user.pk)


class IsOrgAdmin(HasOrgRole):
    """Owner / admin only, regardless of the view's `required_role`."""

    minimum_role = Membership.Role.ADMIN

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        return ROLE_RANK[request.membership.role] >= ROLE_RANK[self.minimum_role]


class TenantViewSetMixin:
    """
    Use on every tenant-owned ViewSet. Guarantees:
      * queryset is always filtered to request.organization
      * new objects are always created inside request.organization (client cannot choose it)
    """

    permission_classes = [HasOrgRole]

    def get_queryset(self):
        return super().get_queryset().filter(organization=self.request.organization)

    def perform_create(self, serializer):
        serializer.save(organization=self.request.organization)


class TenantModelViewSet(TenantViewSetMixin, ModelViewSet):
    pass
