from django.db.models import Count, Exists, OuterRef, Q, Subquery
from drf_spectacular.utils import extend_schema
from rest_framework import filters, mixins, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet

from apps.accounts.apikeys import ApiKeyThrottle
from apps.accounts.models import APIKey
from apps.agents.models import Agent
from apps.core.exceptions import Conflict
from apps.core.filters import bool_param, choice_param, date_param, int_param, uuid_param
from apps.core.tenancy import HasOrgRole, TenantViewSetMixin

from . import engine
from .lifecycle import ALL_OUTCOMES
from .models import Conversation, Message
from .serializers import (
    ChatRequestSerializer,
    ChatResponseSerializer,
    ConversationDetailSerializer,
    ConversationSerializer,
    ConversationUpdateSerializer,
    MessageSerializer,
)


class PlaygroundChatView(APIView):
    """
    Talk to an agent from the dashboard to test it. Needs member role or above because every answer costs AI usage.
    Continue a conversation by sending its `conversation_id` back; leave it out to start a new one.
    """

    permission_classes = [HasOrgRole]
    throttle_classes = [ScopedRateThrottle, ApiKeyThrottle]
    throttle_scope = "playground"
    api_key_scopes = {"POST": "chat"}

    @extend_schema(request=ChatRequestSerializer, responses=ChatResponseSerializer)
    def post(self, request, agent_id):
        agent = Agent.objects.select_related("organization", "website").filter(organization=request.organization, pk=agent_id).first()
        if agent is None:
            raise NotFound()
        if agent.status == Agent.Status.ARCHIVED:
            raise Conflict("This agent is archived. Restore it to test it.")
        ser = ChatRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        # a person testing in the dashboard, or an API key (its chats are channel "api" and belong to that key)
        key = request.auth if isinstance(request.auth, APIKey) else None
        channel = Conversation.Channel.API if key else Conversation.Channel.PLAYGROUND
        owner = f"key:{key.pk}" if key else str(request.user.pk)
        owner_name = key.name[:160] if key else (request.user.get_full_name() if hasattr(request.user, "get_full_name") else "")

        conversation_id = ser.validated_data.get("conversation_id")
        if conversation_id:
            conversation = Conversation.objects.filter(
                organization=request.organization, agent=agent, channel=channel, visitor_id=owner, pk=conversation_id,
            ).first()  # fmt: skip
            if conversation is None:
                raise NotFound("Conversation not found for this agent.")
            if conversation.status != Conversation.Status.ACTIVE:
                raise Conflict("This conversation has been handed off. Start a new one.")
        else:
            conversation = Conversation.objects.create(
                organization=request.organization, agent=agent, channel=channel, visitor_id=owner, visitor_name=owner_name,
            )  # fmt: skip

        try:
            reply = engine.respond(agent, conversation, ser.validated_data["message"])
        except engine.ChatUnavailable as exc:
            return Response({"detail": exc.message, "conversation_id": conversation.pk}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(
            {"conversation_id": conversation.pk, "reply": MessageSerializer(reply.message).data, "sources": reply.sources, "handoff": reply.handoff}
        )


class ConversationViewSet(
    TenantViewSetMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, GenericViewSet
):

    """
    Conversations of the active organization: chats, playground tests and voice calls.

    Filters (all optional, combinable): `search` (words in the messages, or the visitor's name / email), `agent`,
    `channel`, `status`, `outcome`, `handoff` (true/false), `rated` (true/false), `rating`, `min_rating`, `max_rating`,
    `has_lead` (true/false), `date_from`, `date_to` (a date like 2026-10-24, or a date and time; UTC; a plain
    `date_to` includes that whole day). Sort with `ordering`: started_at, duration_seconds, message_count, rating
    (a leading `-` reverses it). Playground test conversations can be deleted; real ones are kept. A person can
    correct the `outcome` and add a `summary` with PATCH.
    """

    api_key_scopes = {"list": "conversations:read", "retrieve": "conversations:read", "partial_update": "conversations:write", "destroy": "conversations:write"}

    queryset = Conversation.objects.all()
    filter_backends = [filters.OrderingFilter]
    ordering_fields = ["started_at", "duration_seconds", "message_count", "rating"]
    ordering = ["-started_at"]
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "retrieve":
            return ConversationDetailSerializer
        if self.action == "partial_update":
            return ConversationUpdateSerializer
        return ConversationSerializer

    def get_queryset(self):
        first_question = Message.objects.filter(conversation=OuterRef("pk"), role=Message.Role.USER, error="").order_by("created_at").values("content")[:1]
        qs = (
            super()
            .get_queryset()
            .select_related("agent")
            .annotate(message_count=Count("messages", distinct=True), lead_count=Count("leads", distinct=True), first_question=Subquery(first_question))
        )
        if self.action == "retrieve":
            qs = qs.prefetch_related("messages", "leads")
        if self.action != "list":
            return qs
        return self._filtered(qs)

    def _filtered(self, qs):
        request = self.request
        params = request.query_params
        agent = uuid_param(request, "agent")
        if agent:
            qs = qs.filter(agent_id=agent)
        channel = choice_param(request, "channel", Conversation.Channel.values)
        if channel:
            qs = qs.filter(channel=channel)
        status = choice_param(request, "status", Conversation.Status.values)
        if status:
            qs = qs.filter(status=status)
        outcome = choice_param(request, "outcome", ALL_OUTCOMES)
        if outcome:
            qs = qs.filter(outcome=outcome)
        handoff = bool_param(request, "handoff")
        if handoff is not None:
            qs = qs.filter(handoff_requested=handoff)
        rated = bool_param(request, "rated")
        if rated is not None:
            qs = qs.filter(rating__isnull=not rated)
        for name, lookup in (("rating", "rating"), ("min_rating", "rating__gte"), ("max_rating", "rating__lte")):
            value = int_param(request, name, 1, 5)
            if value is not None:
                qs = qs.filter(**{lookup: value})
        has_lead = bool_param(request, "has_lead")
        if has_lead is not None:
            qs = qs.filter(lead_count__gt=0) if has_lead else qs.filter(lead_count=0)
        start, end = date_param(request, "date_from"), date_param(request, "date_to", end_of_day=True)
        if start and end and start > end:
            raise ValidationError({"date_from": "date_from must not be after date_to."})
        if start:
            qs = qs.filter(started_at__gte=start)
        if end:
            qs = qs.filter(started_at__lte=end)
        term = params.get("search", "").strip()
        if term:
            if len(term) > 200:
                raise ValidationError({"search": "Search for at most 200 characters."})
            said = Message.objects.filter(conversation=OuterRef("pk"), content__icontains=term)
            qs = qs.filter(Q(Exists(said)) | Q(visitor_name__icontains=term) | Q(visitor_email__icontains=term))
        return qs

    @extend_schema(request=ConversationUpdateSerializer, responses=ConversationDetailSerializer)
    def partial_update(self, request, *args, **kwargs):
        conversation = self.get_object()
        ser = ConversationUpdateSerializer(conversation, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        fresh = self.get_queryset().prefetch_related("messages", "leads").get(pk=conversation.pk)
        return Response(ConversationDetailSerializer(fresh).data)

    def destroy(self, request, *args, **kwargs):
        conversation = self.get_object()
        if conversation.channel != Conversation.Channel.PLAYGROUND:
            raise Conflict("Only playground test conversations can be deleted.")
        conversation.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
