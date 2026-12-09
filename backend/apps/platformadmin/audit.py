"""Every change a platform admin makes is written to the platform log, so there is a record of who did what."""
from apps.core.models import PlatformLog

SOURCE = "platform_admin"


def record(request, message, organization=None, **context):
    PlatformLog.objects.create(
        level=PlatformLog.Level.INFO, source=SOURCE, message=message[:500], organization=organization,
        context={"admin": str(request.user.pk), "admin_email": request.user.email, **context},
    )  # fmt: skip
