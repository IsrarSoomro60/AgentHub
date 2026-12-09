from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("platform/users", views.UserViewSet, basename="platform-user")
router.register("platform/organizations", views.OrganizationViewSet, basename="platform-organization")
router.register("platform/plans", views.PlanViewSet, basename="platform-plan")
router.register("platform/websites", views.WebsiteViewSet, basename="platform-website")
router.register("platform/agents", views.AgentViewSet, basename="platform-agent")
router.register("platform/conversations", views.ConversationViewSet, basename="platform-conversation")
router.register("platform/api-keys", views.ApiKeyViewSet, basename="platform-api-key")
router.register("platform/providers", views.ProviderConfigViewSet, basename="platform-provider")
router.register("platform/logs", views.PlatformLogViewSet, basename="platform-log")
router.register("platform/agent-logs", views.AgentLogViewSet, basename="platform-agent-log")

urlpatterns = [
    path("platform/overview/", views.OverviewView.as_view(), name="platform-overview"),
    path("platform/usage/", views.UsageView.as_view(), name="platform-usage"),
    path("platform/errors/", views.ErrorSummaryView.as_view(), name="platform-errors"),
    path("platform/settings/", views.SettingsView.as_view(), name="platform-settings"),
] + router.urls
