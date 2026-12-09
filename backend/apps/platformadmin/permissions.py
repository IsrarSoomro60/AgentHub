from rest_framework import permissions


class IsPlatformAdmin(permissions.BasePermission):
    """
    The platform's own staff: an active, logged-in person with `is_superuser`.

    Being an owner of an organization means nothing here, and API keys never qualify (they carry no person).
    """

    message = "Platform administrators only."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.is_superuser)
