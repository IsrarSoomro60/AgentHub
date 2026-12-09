import base64
from pathlib import Path

from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.agents.models import Agent
from apps.conversations.models import Conversation
from apps.core.tenancy import HasOrgRole

from . import engine
from .serializers import CallDetailSerializer, CallSerializer, CallTurnResponseSerializer, StartCallSerializer, TurnSerializer


def _agent(request, agent_id):
    agent = Agent.objects.select_related("organization", "website").filter(organization=request.organization, pk=agent_id).first()
    if agent is None:
        raise NotFound()
    return agent


def _call(request, call_id, *, mine=True):
    """A voice call of the active organization. Controlling a call (turn, end) is limited to the person who started it."""
    qs = Conversation.objects.select_related("agent", "agent__website", "agent__organization").filter(
        organization=request.organization, channel=Conversation.Channel.VOICE, pk=call_id
    )
    if mine:
        qs = qs.filter(visitor_id=str(request.user.pk))
    call = qs.first()
    if call is None:
        raise NotFound("Call not found.")
    return call


def _limits(agent, conversation):
    behaviour = (agent.voice_config or {}).get("call_behavior") or {}
    maximum = behaviour.get("max_duration_seconds", 600)
    left = 0 if conversation.ended_at else max(0, int(maximum - engine.elapsed(conversation)))
    return {
        "max_duration_seconds": maximum,
        "seconds_left": left,
        "silence_timeout_seconds": behaviour.get("silence_timeout_seconds", 10),
        "allow_interruptions": behaviour.get("allow_interruptions", True),
    }


def present(agent, result: engine.CallResult) -> dict:
    audio = None
    if result.audio:
        audio = {
            "content_type": result.audio.content_type,
            "base64": base64.b64encode(result.audio.audio).decode("ascii"),
            "latency_ms": result.audio.latency_ms,
        }
    return {
        "call": CallSerializer(result.conversation).data,
        "text": result.text,
        "user_text": result.user_text,
        "audio": audio,
        "ended": result.ended,
        "outcome": result.outcome,
        "handoff": result.handoff,
        "transfer_phone": result.transfer_phone,
        "fallback": result.fallback,
        "error": result.error,
        "timings": result.timings,
        "sources": result.sources,
        "limits": _limits(agent, result.conversation),
    }


class StartCallView(APIView):
    """
    Start a test call with a voice or conversational agent. Needs member role or above because calls use AI and speech
    services. The reply holds the spoken greeting; keep the returned `call.id` for the following turns.
    """

    permission_classes = [HasOrgRole]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "voice"

    @extend_schema(request=StartCallSerializer, responses={201: CallTurnResponseSerializer})
    def post(self, request, agent_id):
        agent = _agent(request, agent_id)
        ser = StartCallSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            result = engine.start_call(
                agent, caller_id=request.user.pk, caller_name=getattr(request.user, "full_name", "") or "",
                respect_hours=not ser.validated_data["ignore_business_hours"],
            )  # fmt: skip
        except engine.CallUnavailable as exc:
            return Response({"detail": exc.message}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(present(agent, result), status=status.HTTP_201_CREATED)


class CallTurnView(APIView):
    """
    One exchange in a call. Send the caller's recording as multipart field `audio` (webm, ogg, wav, mp3, mp4 or flac),
    or typed `text` (also lets the built-in demo be tried without a microphone). Send nothing when the caller stayed
    silent: the agent asks again and hangs up after a few silences.
    """

    permission_classes = [HasOrgRole]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "voice_turn"

    @extend_schema(request=TurnSerializer, responses=CallTurnResponseSerializer)
    def post(self, request, call_id):
        call = _call(request, call_id)
        ser = TurnSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        upload = ser.validated_data.get("audio")
        result = engine.handle_turn(
            call.agent, call,
            audio=upload.read() if upload else None, content_type=(upload.content_type if upload else "") or "",
            text=ser.validated_data.get("text"),
        )  # fmt: skip
        return Response(present(call.agent, result))


class EndCallView(APIView):
    """Hang up. Safe to call twice; the first outcome is kept."""

    permission_classes = [HasOrgRole]

    @extend_schema(request=None, responses=CallSerializer)
    def post(self, request, call_id):
        call = _call(request, call_id)
        return Response(CallSerializer(engine.end_call(call, "completed")).data)


class CallDetailView(APIView):
    """Status, length, outcome and full transcript of a call of this organization."""

    permission_classes = [HasOrgRole]

    @extend_schema(responses=CallDetailSerializer)
    def get(self, request, call_id):
        call = (
            Conversation.objects.select_related("agent")
            .prefetch_related("messages")
            .filter(organization=request.organization, channel=Conversation.Channel.VOICE, pk=call_id)
            .first()
        )
        if call is None:
            raise NotFound("Call not found.")
        return Response(CallDetailSerializer(call).data)


TEST_PAGE = Path(__file__).parent / "voice_test.html"


def voice_test_page(request):
    """The browser page for trying a voice agent. It holds no secrets: people sign in on it like anywhere else."""
    response = HttpResponse(TEST_PAGE.read_text(encoding="utf-8"), content_type="text/html; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    response["Permissions-Policy"] = "microphone=(self)"
    return response
