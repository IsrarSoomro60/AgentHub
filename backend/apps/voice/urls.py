from django.urls import path

from .views import CallDetailView, CallTurnView, EndCallView, StartCallView, voice_test_page

urlpatterns = [
    path("agents/<uuid:agent_id>/calls/", StartCallView.as_view(), name="call-start"),
    path("calls/<uuid:call_id>/", CallDetailView.as_view(), name="call-detail"),
    path("calls/<uuid:call_id>/turn/", CallTurnView.as_view(), name="call-turn"),
    path("calls/<uuid:call_id>/end/", EndCallView.as_view(), name="call-end"),
]

# served outside /api/ so the address is short: /voice-test/
root_urlpatterns = [path("voice-test/", voice_test_page, name="voice-test")]
