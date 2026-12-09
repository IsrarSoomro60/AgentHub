from django.conf import settings
from django.db.models import Count
from django.http import HttpResponse
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import filters, serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.models import Membership
from apps.core.exceptions import Conflict
from apps.core.filters import uuid_param
from apps.core.tenancy import ROLE_RANK, TenantModelViewSet
from apps.providers.base import ProviderError
from apps.providers.registry import get_tts_provider

from . import lifecycle, readiness
from .models import Agent, generate_public_key
from apps.accounts import plans

from .serializers import AgentLogSerializer, AgentSerializer, DuplicateSerializer, VoicePreviewSerializer

S = Agent.Status


class AgentViewSet(TenantModelViewSet):
    """
    AI agents of the active organization (chatbot, voice or both).

    Life cycle actions: `test`, `publish`, `pause`, `archive`, `restore`. Also `duplicate`, `readiness`, `logs`.
    Archived agents are hidden from the list unless `?status=archived` or `?include_archived=true`.
    """

    queryset = Agent.objects.all()
    serializer_class = AgentSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "description"]
    ordering_fields = ["name", "created_at", "updated_at", "status"]
    ordering = ["-created_at"]
    throttle_scope = None  # only set per action (voice preview), which lets the action's own scope apply
    api_key_scopes = {"list": "agents:read", "retrieve": "agents:read"}  # keys may read agents; changing them needs a person

    @property
    def required_role(self):
        if self.action in ("destroy", "rotate_key"):
            return Membership.Role.ADMIN
        if self.action in ("readiness", "logs"):
            return Membership.Role.VIEWER
        return None

    def _is_admin(self):
        return ROLE_RANK[self.request.membership.role] >= ROLE_RANK[Membership.Role.ADMIN]

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("website")
            .prefetch_related("knowledge_bases")
            .annotate(conversations_count=Count("conversations", distinct=True), leads_count=Count("leads", distinct=True))
        )
        if self.action != "list":
            return qs
        params = self.request.query_params
        website = uuid_param(self.request, "website")
        if website:
            qs = qs.filter(website_id=website)
        agent_type = params.get("agent_type")
        if agent_type:
            if agent_type not in Agent.AgentType.values:
                raise ValidationError({"agent_type": f"Choose one of: {', '.join(Agent.AgentType.values)}."})
            qs = qs.filter(agent_type=agent_type)
        wanted = params.get("status")
        if wanted:
            if wanted not in S.values:
                raise ValidationError({"status": f"Choose one of: {', '.join(S.values)}."})
            return qs.filter(status=wanted)
        if params.get("include_archived", "").lower() not in ("1", "true", "yes"):
            qs = qs.exclude(status=S.ARCHIVED)
        return qs

    def _fresh(self, pk):
        """Re-read with the counts so the response is complete."""
        return self.get_queryset().get(pk=pk)

    # ---- CRUD ----------------------------------------------------------------
    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        plans.check_agents(request.organization)
        agent = ser.save(organization=request.organization)
        lifecycle.log_event(agent, "created", user=request.user)
        return Response(self.get_serializer(self._fresh(agent.pk)).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        agent = self.get_object()
        if agent.status == S.ARCHIVED:
            raise Conflict("This agent is archived. Restore it before editing.")
        ser = self.get_serializer(agent, data=request.data, partial=kwargs.pop("partial", False))
        ser.is_valid(raise_exception=True)
        ser.save()
        lifecycle.log_event(agent, "updated", user=request.user, fields=sorted(request.data.keys()) if hasattr(request.data, "keys") else [])
        return Response(self.get_serializer(self._fresh(agent.pk)).data)

    def destroy(self, request, *args, **kwargs):
        agent = self.get_object()
        if agent.status == S.PUBLISHED:
            raise Conflict("A published agent cannot be deleted. Pause or archive it first.")
        agent.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ---- life cycle ------------------------------------------------------------
    def _transition(self, request, pk, target):
        agent = self.get_object()  # tenant scoped: another organization's agent is a 404
        lifecycle.change_status(agent.pk, target, user=request.user, is_admin=self._is_admin())
        return Response(self.get_serializer(self._fresh(agent.pk)).data)

    @extend_schema(request=None, responses=AgentSerializer)
    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Move to 'testing': the agent can be tried in the playground."""
        return self._transition(request, pk, S.TESTING)

    @extend_schema(request=None, responses=AgentSerializer)
    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        """Go live. Admin or owner only; blocked until the readiness check has no errors."""
        return self._transition(request, pk, S.PUBLISHED)

    @extend_schema(request=None, responses=AgentSerializer)
    @action(detail=True, methods=["post"])
    def pause(self, request, pk=None):
        return self._transition(request, pk, S.PAUSED)

    @extend_schema(request=None, responses=AgentSerializer)
    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        return self._transition(request, pk, S.ARCHIVED)

    @extend_schema(request=None, responses=AgentSerializer)
    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        """Bring an archived agent back as a draft."""
        agent = self.get_object()
        if agent.status != S.ARCHIVED:
            raise Conflict("Only an archived agent can be restored.")
        plans.check_agents(request.organization)  # a restored agent counts again
        return self._transition(request, pk, S.DRAFT)

    @extend_schema(request=DuplicateSerializer, responses={201: AgentSerializer})
    @action(detail=True, methods=["post"])
    def duplicate(self, request, pk=None):
        source = self.get_object()
        ser = DuplicateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        plans.check_agents(request.organization)
        copy = lifecycle.duplicate_agent(source, user=request.user, name=ser.validated_data.get("name"))
        return Response(self.get_serializer(self._fresh(copy.pk)).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        responses=inline_serializer(
            "Readiness",
            {"ready": serializers.BooleanField(), "errors": serializers.ListField(child=serializers.DictField()), "warnings": serializers.ListField(child=serializers.DictField())},
        )
    )
    @action(detail=True, methods=["get"])
    def readiness(self, request, pk=None):
        """Checklist: what still blocks publishing (errors) and what is worth fixing (warnings)."""
        return Response(readiness.evaluate(self.get_object()).as_dict())

    @extend_schema(
        responses=inline_serializer(
            "EmbedInfo",
            {
                "public_key": serializers.CharField(),
                "script_url": serializers.CharField(),
                "snippet": serializers.CharField(),
                "live": serializers.BooleanField(),
                "allowed_domains": serializers.ListField(child=serializers.CharField()),
                "notes": serializers.ListField(child=serializers.CharField()),
            },
        )
    )
    @action(detail=True, methods=["get"])
    def embed(self, request, pk=None):
        """The snippet to paste before </body> on the customer's website, and whether it will work yet."""
        agent = self.get_object()
        base = (settings.PUBLIC_BASE_URL or request.build_absolute_uri("/")).rstrip("/")
        script_url = f"{base}/widget.js"
        notes = []
        if agent.status != S.PUBLISHED:
            notes.append("The widget stays hidden until the agent is published.")
        if agent.agent_type == Agent.AgentType.VOICE:
            notes.append("Voice-only agents have no chat widget.")
        if not agent.website.allowed_domains:
            notes.append("No allowed domains are set on the website, so any site could embed this widget. Add your domains.")
        return Response(
            {
                "public_key": agent.public_key,
                "script_url": script_url,
                "snippet": f'<script src="{script_url}" data-agent="{agent.public_key}" async></script>',
                "live": agent.status == S.PUBLISHED and agent.agent_type != Agent.AgentType.VOICE,
                "allowed_domains": agent.website.allowed_domains,
                "notes": notes,
            }
        )

    @extend_schema(request=None, responses=AgentSerializer)
    @action(detail=True, methods=["post"], url_path="rotate-key")
    def rotate_key(self, request, pk=None):
        """Issue a new public key. The old snippet stops working at once, so use it only if the key is being abused."""
        agent = self.get_object()
        agent.public_key = generate_public_key()
        agent.save(update_fields=["public_key", "updated_at"])
        lifecycle.log_event(agent, "public_key_rotated", user=request.user)
        return Response(self.get_serializer(self._fresh(agent.pk)).data)

    @extend_schema(request=VoicePreviewSerializer, responses={(200, "audio/mpeg"): bytes})
    @action(detail=True, methods=["post"], url_path="voice/preview", throttle_classes=[ScopedRateThrottle], throttle_scope="voice")
    def voice_preview(self, request, pk=None):
        """Hear the agent's configured voice. Body: `{"text": "..."}` (default: the call greeting). Returns the audio."""
        agent = self.get_object()
        if agent.agent_type == Agent.AgentType.CHATBOT:
            raise Conflict("This agent is a chatbot and has no voice. Create a voice or conversational agent.")
        ser = VoicePreviewSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        voice = agent.voice_config or {}
        text = ser.validated_data.get("text") or voice.get("greeting") or ""
        try:
            speech = get_tts_provider(voice.get("tts_provider", "")).synthesize(
                text, voice=voice.get("tts_voice", ""), model=voice.get("tts_model") or None, speed=voice.get("speed", 1.0)
            )
        except ProviderError as exc:
            lifecycle.log_event(agent, "voice_preview_failed", user=request.user, level="error", message=exc.message)
            return Response({"detail": exc.message}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        lifecycle.log_event(agent, "voice_preview", user=request.user, latency_ms=speech.latency_ms, provider=voice.get("tts_provider"))
        response = HttpResponse(speech.audio, content_type=speech.content_type)
        response["Cache-Control"] = "no-store"
        response["X-Latency-Ms"] = str(speech.latency_ms)
        return response

    @extend_schema(responses=AgentLogSerializer(many=True))
    @action(detail=True, methods=["get"])
    def logs(self, request, pk=None):
        """Activity log of this agent (newest first)."""
        agent = self.get_object()
        qs = agent.logs.all()
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(AgentLogSerializer(page, many=True).data)
