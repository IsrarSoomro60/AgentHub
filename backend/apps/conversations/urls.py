from django.urls import path
from rest_framework.routers import DefaultRouter

from .lead_api import LeadViewSet
from .views import ConversationViewSet, PlaygroundChatView

router = DefaultRouter()
router.register("conversations", ConversationViewSet, basename="conversation")
router.register("leads", LeadViewSet, basename="lead")

urlpatterns = [path("agents/<uuid:agent_id>/chat/", PlaygroundChatView.as_view(), name="agent-chat")] + router.urls
