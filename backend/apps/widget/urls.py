from django.urls import path

from .views import PublicChatView, PublicConfigView, PublicEndView, PublicHistoryView, PublicLeadView, PublicRatingView, widget_js

urlpatterns = [
    path("public/agents/<str:key>/config/", PublicConfigView.as_view(), name="public-config"),
    path("public/agents/<str:key>/chat/", PublicChatView.as_view(), name="public-chat"),
    path("public/agents/<str:key>/conversations/<uuid:conversation_id>/", PublicHistoryView.as_view(), name="public-history"),
    path("public/agents/<str:key>/conversations/<uuid:conversation_id>/end/", PublicEndView.as_view(), name="public-end"),
    path("public/agents/<str:key>/conversations/<uuid:conversation_id>/rating/", PublicRatingView.as_view(), name="public-rating"),
    path("public/agents/<str:key>/leads/", PublicLeadView.as_view(), name="public-lead"),
]
root_urlpatterns = [path("widget.js", widget_js, name="widget-js")]
