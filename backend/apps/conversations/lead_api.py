import csv

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import filters, serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounts.models import Membership
from apps.agents.models import Agent
from apps.core.filters import bool_param, choice_param, date_param, uuid_param
from apps.core.tenancy import TenantModelViewSet, actor_label

from . import leadflow
from .models import AgentLog, Conversation, Lead

PHONE_PATTERN = r"^\+?[0-9][0-9\s\-()]{5,29}$"
EXPORT_LIMIT = 10000


class LeadSerializer(serializers.ModelSerializer):
    agent_name = serializers.CharField(source="agent.name", read_only=True)

    class Meta:
        model = Lead
        fields = ("id", "agent", "agent_name", "conversation", "name", "email", "phone", "company", "requirements", "source", "created_at", "updated_at")
        read_only_fields = fields


class _LeadFields(serializers.ModelSerializer):
    name = serializers.CharField(required=False, allow_blank=True, max_length=160)
    email = serializers.EmailField(required=False, allow_blank=True, max_length=254)
    phone = serializers.RegexField(PHONE_PATTERN, required=False, allow_blank=True, max_length=32, error_messages={"invalid": "Enter a valid phone number."})
    company = serializers.CharField(required=False, allow_blank=True, max_length=160)
    requirements = serializers.CharField(required=False, allow_blank=True, max_length=2000)

    def _check_contact(self, merged):
        if not any((merged.get(k) or "").strip() for k in ("name", "email", "phone")):
            raise serializers.ValidationError("Give at least a name, an email or a phone number.")

    class Meta:
        model = Lead
        fields = ("name", "email", "phone", "company", "requirements")


class LeadUpdateSerializer(_LeadFields):
    def validate(self, attrs):
        self._check_contact({**{k: getattr(self.instance, k) for k in ("name", "email", "phone")}, **attrs})
        return attrs


class LeadCreateSerializer(_LeadFields):
    agent = serializers.PrimaryKeyRelatedField(queryset=Agent.objects.none())
    conversation = serializers.PrimaryKeyRelatedField(queryset=Conversation.objects.none(), required=False, allow_null=True)

    class Meta(_LeadFields.Meta):
        fields = ("agent", "conversation") + _LeadFields.Meta.fields

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        org = getattr(self.context.get("request"), "organization", None)  # only this organization's agents and conversations can be named
        if org is not None:
            self.fields["agent"].queryset = Agent.objects.filter(organization=org)
            self.fields["conversation"].queryset = Conversation.objects.filter(organization=org)

    def validate(self, attrs):
        self._check_contact(attrs)
        conversation = attrs.get("conversation")
        if conversation is not None and conversation.agent_id != attrs["agent"].pk:
            raise serializers.ValidationError({"conversation": "This conversation belongs to a different agent."})
        return attrs


def _cell(value):
    """Spreadsheet programs run cells that start with = + - @ as formulas: neutralise them in exports."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


class LeadViewSet(TenantModelViewSet):
    """
    Leads collected by the organization's agents (in chats, calls and the website form), plus ones added by hand.

    Filters: `search` (name, email, phone, company, requirements), `agent`, `conversation`, `source`
    (chatbot, voice, playground, api, manual), `has_email`, `has_phone` (true/false), `date_from`, `date_to`
    (a date like 2026-10-24 or a date and time, UTC; a plain `date_to` includes the whole day).
    `ordering`: created_at, name (a leading `-` reverses). `export/` downloads the filtered list as CSV.
    """

    queryset = Lead.objects.all()
    serializer_class = LeadSerializer
    filter_backends = [filters.OrderingFilter]
    ordering_fields = ["created_at", "name"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    api_key_scopes = {"list": "leads:read", "retrieve": "leads:read", "export": "leads:read", "create": "leads:write", "partial_update": "leads:write", "destroy": "leads:write"}

    @property
    def required_role(self):
        return Membership.Role.MEMBER if self.action == "export" else None  # a bulk download of personal data needs more than read access

    def get_serializer_class(self):
        return {"create": LeadCreateSerializer, "partial_update": LeadUpdateSerializer}.get(self.action, LeadSerializer)

    def get_queryset(self):
        qs = super().get_queryset().select_related("agent")
        if self.action not in ("list", "export"):
            return qs
        request = self.request
        agent = uuid_param(request, "agent")
        if agent:
            qs = qs.filter(agent_id=agent)
        conversation = uuid_param(request, "conversation")
        if conversation:
            qs = qs.filter(conversation_id=conversation)
        source = choice_param(request, "source", leadflow.SOURCES)
        if source:
            qs = qs.filter(source=source)
        for name, field in (("has_email", "email"), ("has_phone", "phone")):
            flag = bool_param(request, name)
            if flag is not None:
                qs = qs.exclude(**{field: ""}) if flag else qs.filter(**{field: ""})
        start, end = date_param(request, "date_from"), date_param(request, "date_to", end_of_day=True)
        if start and end and start > end:
            raise ValidationError({"date_from": "date_from must not be after date_to."})
        if start:
            qs = qs.filter(created_at__gte=start)
        if end:
            qs = qs.filter(created_at__lte=end)
        term = request.query_params.get("search", "").strip()
        if term:
            if len(term) > 200:
                raise ValidationError({"search": "Search for at most 200 characters."})
            qs = qs.filter(
                Q(name__icontains=term) | Q(email__icontains=term) | Q(phone__icontains=term) | Q(company__icontains=term) | Q(requirements__icontains=term)
            )
        return qs

    @extend_schema(request=LeadCreateSerializer, responses={201: LeadSerializer})
    def create(self, request, *args, **kwargs):
        ser = LeadCreateSerializer(data=request.data, context=self.get_serializer_context())
        ser.is_valid(raise_exception=True)
        lead = Lead.objects.create(organization=request.organization, source="manual", **ser.validated_data)
        AgentLog.objects.create(organization=request.organization, agent=lead.agent, conversation=lead.conversation, event="lead_added_manually", detail={"lead_id": str(lead.pk), "by": actor_label(request)})
        return Response(LeadSerializer(lead).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=LeadUpdateSerializer, responses=LeadSerializer)
    def partial_update(self, request, *args, **kwargs):
        lead = self.get_object()
        ser = LeadUpdateSerializer(lead, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(LeadSerializer(lead).data)

    @extend_schema(responses={(200, "text/csv"): bytes})
    @action(detail=False, methods=["get"])
    def export(self, request):
        """The leads matching the filters as a CSV file (up to 10,000 rows, newest first)."""
        qs = self.filter_queryset(self.get_queryset())
        total = qs.count()
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="leads-{timezone.now():%Y-%m-%d}.csv"'
        response["Cache-Control"] = "no-store"
        response["X-Total-Count"] = str(total)
        response["X-Truncated"] = "true" if total > EXPORT_LIMIT else "false"
        response.write("﻿")  # so Excel reads accented and non-Latin names correctly
        writer = csv.writer(response)
        writer.writerow(["Date (UTC)", "Name", "Email", "Phone", "Company", "Requirements", "Source", "Agent", "Conversation ID"])
        for lead in qs[:EXPORT_LIMIT]:
            writer.writerow([
                _cell(lead.created_at.strftime("%Y-%m-%d %H:%M:%S")), _cell(lead.name), _cell(lead.email), _cell(lead.phone), _cell(lead.company),
                _cell(lead.requirements), _cell(lead.source), _cell(lead.agent.name), _cell(lead.conversation_id or ""),
            ])  # fmt: skip
        return response
