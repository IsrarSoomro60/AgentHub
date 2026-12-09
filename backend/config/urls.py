from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from apps.voice.urls import root_urlpatterns as voice_root_urls
from apps.widget.urls import root_urlpatterns as widget_root_urls
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.websites.urls")),
    path("api/v1/", include("apps.knowledge.urls")),
    path("api/v1/", include("apps.providers.urls")),
    path("api/v1/", include("apps.agents.urls")),
    path("api/v1/", include("apps.conversations.urls")),
    path("api/v1/", include("apps.widget.urls")),
    path("api/v1/", include("apps.voice.urls")),
    path("api/v1/", include("apps.analytics.urls")),
    path("api/v1/", include("apps.platformadmin.urls")),
    *widget_root_urls,
    *voice_root_urls,
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler404 = "apps.core.exceptions.not_found"
handler500 = "apps.core.exceptions.server_error"
