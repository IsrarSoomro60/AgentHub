from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.agents.models import Agent
from apps.conversations import engine, leadflow, lifecycle
from apps.conversations.models import AgentLog, Conversation, Message

from .origin import origin_allowed
from .serializers import (
    PublicChatResponseSerializer,
    PublicChatSerializer,
    PublicConfigSerializer,
    PublicEndResponseSerializer,
    PublicLeadResponseSerializer,
    PublicLeadSerializer,
    PublicMessageSerializer,
    PublicRatingResponseSerializer,
    PublicRatingSerializer,
    VisitorSerializer,
)

WIDGET_JS = Path(__file__).parent / "widget.js"
BUSY = "This assistant is very busy right now. Please try again in a little while."


def get_live_agent(request, key) -> Agent:
    """A published chat agent whose website allows the calling page. Anything else looks like 'not found' to visitors."""
    agent = Agent.objects.select_related("website", "organization").filter(public_key=key).first()
    if (
        agent is None
        or agent.status != Agent.Status.PUBLISHED
        or agent.agent_type == Agent.AgentType.VOICE
        or not agent.organization.is_active
    ):
        raise NotFound("This assistant is not available.")
    if not origin_allowed(agent, request.headers.get("Origin", "")):
        raise PermissionDenied("This website is not allowed to use this assistant.")
    return agent


class PublicView(APIView):
    """Visitors have no account: no authentication, abuse is limited by IP rate limits and per-agent caps."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]


def _contact(agent):
    cfg = agent.handoff_config or {}
    contact = {"method": cfg.get("method", "")}
    for key in ("email", "phone", "form_url"):
        if cfg.get(key):
            contact[key] = cfg[key]
    return contact


class PublicConfigView(PublicView):
    throttle_scope = "widget_read"

    @extend_schema(responses=PublicConfigSerializer, auth=[])
    def get(self, request, key):
        agent = get_live_agent(request, key)
        widget = dict(agent.widget_config or {})
        name = widget.pop("name", "") or agent.name
        lead = leadflow.config(agent)
        form = {"enabled": False}
        if lead:
            form = {"enabled": True, "fields": lead["fields"], "required_fields": [f for f in lead["fields"] if f in lead["required"]], "success_message": lead["success"]}
        return Response({"name": name, "welcome_message": agent.welcome_message, "language": agent.language, "widget": widget, "lead": form})


class PublicChatView(PublicView):
    throttle_scope = "widget"

    @extend_schema(request=PublicChatSerializer, responses=PublicChatResponseSerializer, auth=[])
    def post(self, request, key):
        agent = get_live_agent(request, key)
        ser = PublicChatSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        self._check_agent_budget(agent)

        if data.get("conversation_id"):
            conversation = Conversation.objects.filter(
                organization=agent.organization, agent=agent, channel=Conversation.Channel.WIDGET,
                visitor_id=data["visitor_id"], pk=data["conversation_id"],
            ).first()  # fmt: skip
            if conversation is None:
                raise NotFound("Conversation not found.")
            if conversation.status == Conversation.Status.ENDED or conversation.ended_at:
                return Response({"detail": "This conversation has ended. Start a new one."}, status=status.HTTP_409_CONFLICT)
            if conversation.status != Conversation.Status.ACTIVE:
                return Response({"detail": "This conversation was passed to our team. Start a new one."}, status=status.HTTP_409_CONFLICT)
        else:
            self._tidy(agent)
            page = data.get("page_url", "")
            conversation = Conversation.objects.create(
                organization=agent.organization, agent=agent, channel=Conversation.Channel.WIDGET,
                visitor_id=data["visitor_id"],
                page_url=page if urlparse(page).scheme in ("http", "https") else "",
                user_agent=request.headers.get("User-Agent", "")[:300],
            )  # fmt: skip

        try:
            reply = engine.respond(agent, conversation, data["message"])
        except engine.ChatUnavailable as exc:
            return Response({"detail": exc.message, "conversation_id": conversation.pk}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        body = {"conversation_id": conversation.pk, "reply": PublicMessageSerializer(reply.message).data, "handoff": reply.handoff}
        if reply.handoff:
            body["handoff_contact"] = _contact(agent)
        return Response(body)

    @staticmethod
    def _tidy(agent):
        """Close this organization's forgotten chats, at most once every five minutes."""
        if cache.add(f"stale-chats:{agent.organization_id}", 1, timeout=300):
            lifecycle.close_stale_conversations(agent.organization_id)

    @staticmethod
    def _check_agent_budget(agent):
        """A ceiling on what one agent can spend per hour, however many different visitors or IP addresses are used."""
        key = f"widget-budget:{agent.pk}:{timezone.now():%Y%m%d%H}"
        cache.add(key, 0, timeout=3700)
        if cache.incr(key) > settings.WIDGET_AGENT_HOURLY_LIMIT:
            raise Throttled(detail=BUSY)


class PublicHistoryView(PublicView):
    throttle_scope = "widget_read"

    @extend_schema(
        parameters=[OpenApiParameter("visitor_id", str, required=True)], responses=PublicMessageSerializer(many=True), auth=[]
    )
    def get(self, request, key, conversation_id):
        agent = get_live_agent(request, key)
        ser = VisitorSerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        conversation = Conversation.objects.filter(
            organization=agent.organization, agent=agent, channel=Conversation.Channel.WIDGET,
            visitor_id=ser.validated_data["visitor_id"], pk=conversation_id,
        ).first()  # fmt: skip
        if conversation is None:
            raise NotFound("Conversation not found.")
        rows = conversation.messages.filter(error="").exclude(role=Message.Role.SYSTEM).order_by("created_at")[: settings.CHAT_MAX_CONVERSATION_MESSAGES]
        return Response({"status": conversation.status, "messages": PublicMessageSerializer(rows, many=True).data})


def widget_js(request):
    """The embeddable script. Public and cacheable; it carries no secrets."""
    response = HttpResponse(WIDGET_JS.read_text(encoding="utf-8"), content_type="application/javascript; charset=utf-8")
    response["Cache-Control"] = "public, max-age=300"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _visitors_conversation(agent, visitor_id, conversation_id) -> Conversation:
    conversation = Conversation.objects.filter(
        organization=agent.organization, agent=agent, channel=Conversation.Channel.WIDGET, visitor_id=visitor_id, pk=conversation_id
    ).first()  # fmt: skip
    if conversation is None:
        raise NotFound("Conversation not found.")
    return conversation


class PublicEndView(PublicView):
    """The visitor pressed "End chat". Ending twice is harmless."""

    throttle_scope = "widget"

    @extend_schema(request=VisitorSerializer, responses=PublicEndResponseSerializer, auth=[])
    def post(self, request, key, conversation_id):
        agent = get_live_agent(request, key)
        ser = VisitorSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        conversation = lifecycle.end_conversation(_visitors_conversation(agent, ser.validated_data["visitor_id"], conversation_id))
        return Response({"status": conversation.status, "outcome": conversation.outcome})


class PublicRatingView(PublicView):
    """The visitor rates the conversation from 1 to 5, with an optional comment. A new rating replaces the old one."""

    throttle_scope = "widget"

    @extend_schema(request=PublicRatingSerializer, responses=PublicRatingResponseSerializer, auth=[])
    def post(self, request, key, conversation_id):
        agent = get_live_agent(request, key)
        ser = PublicRatingSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        conversation = _visitors_conversation(agent, data["visitor_id"], conversation_id)
        if not conversation.messages.filter(role=Message.Role.ASSISTANT, error="").exists():
            return Response({"detail": "There is nothing to rate yet."}, status=status.HTTP_409_CONFLICT)
        conversation.rating = data["rating"]
        conversation.rating_comment = data.get("comment", "")
        conversation.save(update_fields=["rating", "rating_comment", "updated_at"])
        AgentLog.objects.create(
            organization_id=conversation.organization_id, agent=agent, conversation=conversation, event="rated", detail={"rating": data["rating"]}
        )
        return Response({"rating": conversation.rating})


class PublicLeadView(PublicView):
    """
    The widget's contact form. The same checks as asking in the chat: only the fields the agent collects are used, required
    ones must be present, and each value is validated. One lead per conversation: sending the form again updates it.
    """

    throttle_scope = "widget"

    @extend_schema(request=PublicLeadSerializer, responses={(200, PublicLeadResponseSerializer): None, (201, PublicLeadResponseSerializer): None}, auth=[])
    def post(self, request, key):
        agent = get_live_agent(request, key)
        ser = PublicLeadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        cfg = leadflow.config(agent)
        if cfg is None:
            return Response({"detail": "This assistant does not collect contact details."}, status=status.HTTP_409_CONFLICT)

        errors, cleaned = {}, {}
        for field in cfg["fields"]:
            raw = (data.get(field) or "").strip()
            if not raw:
                if field in cfg["required"]:
                    errors[field] = "This field is required."
                continue
            value, problem = leadflow.clean_value(field, raw)
            if value is None:
                errors[field] = problem
            else:
                cleaned[field] = value
        if errors:
            raise ValidationError(errors)
        if not cleaned:
            raise ValidationError({"detail": "Please fill in at least one field."})

        conversation = _visitors_conversation(agent, data["visitor_id"], data["conversation_id"]) if data.get("conversation_id") else None
        self._check_budget(agent)
        _, created = leadflow.store_lead(agent, conversation, cleaned, "chatbot")
        return Response({"message": cfg["success"]}, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @staticmethod
    def _check_budget(agent):
        """Contact forms cost nothing to send but fill the database: cap what one agent accepts per hour."""
        key = f"widget-leads:{agent.pk}:{timezone.now():%Y%m%d%H}"
        cache.add(key, 0, timeout=3700)
        if cache.incr(key) > settings.WIDGET_AGENT_HOURLY_LEADS:
            raise Throttled(detail=BUSY)
