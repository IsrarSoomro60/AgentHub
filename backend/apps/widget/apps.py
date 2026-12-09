from django.apps import AppConfig


class WidgetConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.widget"

    def ready(self):
        from corsheaders.signals import check_request_enabled

        from .cors import allow_widget_origin

        check_request_enabled.connect(allow_widget_origin, dispatch_uid="widget-cors")
