from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class SystemSetting(TimeStampedModel):
    """A platform-wide switch changed by platform admins. Only keys listed in `sysconfig.DEFINITIONS` are used."""

    key = models.CharField(max_length=64, unique=True)
    value = models.JSONField(default=None, null=True, blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return self.key
