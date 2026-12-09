"""
The platform administrator API (`/api/v1/platform/...`). Only platform staff (`is_superuser`) can use it.

It shows how the platform is used and lets staff act when something must stop (suspend a user or an organization,
pause an agent, revoke a key) or be configured (plans, AI providers, settings). Customers' conversation texts, visitor
details and leads are never shown here. Every change is written to the platform log.
"""
from datetime import timedelta

from django.db.models import Count, F, IntegerField, Max as Max_, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.accounts.models import APIKey, Membership, Organization, Plan, User
from apps.agents import lifecycle
from apps.agents.models import Agent
from apps.analytics import ranges
from apps.conversations.models import AgentLog, Conversation, Lead, Message
from apps.core.exceptions import Conflict
from apps.core.filters import bool_param, choice_param, date_param, int_param, uuid_param
from apps.core.models import PlatformLog, ProviderConfig
from apps.websites.models import Website

from . import audit, serializers as s, sysconfig
from .permissions import IsPlatformAdmin


def sub_count(model, field):
    """A count per outer row, as a subquery (several joined counts would multiply each other)."""
    inner = model.objects.filter(**{field: OuterRef("pk")}).order_by().values(field).annotate(c=Count("pk")).values("c")[:1]
    return Coalesce(Subquery(inner, output_field=IntegerField()), 0)


def apply_dates(qs, request, field):
    start, end = date_param(request, "date_from"), date_param(request, "date_to", end_of_day=True)
    if start and end and start > end:
        raise ValidationError({"date_from": "date_from must not be after date_to."})
    if start:
        qs = qs.filter(**{f"{field}__gte": start})
    if end:
        qs = qs.filter(**{f"{field}__lte": end})
    return qs


def apply_search(qs, request, *fields):
    term = request.query_params.get("search", "").strip()
    if not term:
        return qs
    if len(term) > 200:
        raise ValidationError({"search": "Search for at most 200 characters."})
    query = Q()
    for field in fields:
        query |= Q(**{f"{field}__icontains": term})
    return qs.filter(query)


def apply_ordering(qs, request, allowed, default):
    wanted = request.query_params.get("ordering", "")
    if not wanted:
        return qs.order_by(*default)
    if wanted.lstrip("-") not in allowed:
        raise ValidationError({"ordering": f"Order by one of: {', '.join(allowed)} (a leading - reverses)."})
    return qs.order_by(wanted, "pk")


class PlatformViewSet(viewsets.GenericViewSet):
    permission_classes = [IsPlatformAdmin]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):  # overridden by every view; the schema generator also calls it
        return self.queryset.all()


class ReadOnly(mixins.ListModelMixin, mixins.RetrieveModelMixin, PlatformViewSet):
    pass


# =============================================================================== people
class UserViewSet(ReadOnly):
    """Every account on the platform. `suspend` stops a person from logging in and ends their sessions."""

    queryset = User.objects.all()
    serializer_class = s.AdminUserSerializer

    def get_queryset(self):
        qs = User.objects.prefetch_related("memberships__organization")
        if self.action != "list":
            return qs
        r = self.request
        for param, field in (("is_active", "is_active"), ("email_verified", "email_verified"), ("is_superuser", "is_superuser")):
            flag = bool_param(r, param)
            if flag is not None:
                qs = qs.filter(**{field: flag})
        org = uuid_param(r, "organization")
        if org:
            qs = qs.filter(memberships__organization_id=org)
        qs = apply_dates(apply_search(qs, r, "email", "full_name"), r, "date_joined")
        return apply_ordering(qs, r, ("date_joined", "email", "last_login"), ("-date_joined", "pk"))

    @extend_schema(request=None, responses=s.AdminUserSerializer)
    @action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        user = self.get_object()
        if user.pk == request.user.pk:
            raise ValidationError({"detail": "You cannot suspend yourself."})
        if user.is_superuser:
            raise ValidationError({"detail": "A platform administrator cannot be suspended here. Remove their admin rights first."})
        if user.is_active:
            user.is_active = False
            user.save(update_fields=["is_active"])
            for token in OutstandingToken.objects.filter(user=user):  # sessions end now, not at the next refresh
                BlacklistedToken.objects.get_or_create(token=token)
            audit.record(request, f"Suspended user {user.email}", user=str(user.pk))
        return Response(s.AdminUserSerializer(self.get_object()).data)

    @extend_schema(request=None, responses=s.AdminUserSerializer)
    @action(detail=True, methods=["post"])
    def unsuspend(self, request, pk=None):
        user = self.get_object()
        if not user.is_active:
            user.is_active = True
            user.save(update_fields=["is_active"])
            audit.record(request, f"Unsuspended user {user.email}", user=str(user.pk))
        return Response(s.AdminUserSerializer(self.get_object()).data)


class OrganizationViewSet(mixins.UpdateModelMixin, ReadOnly):
    """Every organization (customer account). `suspend` switches off its logins, widgets and API keys at once."""

    queryset = Organization.objects.all()

    def get_serializer_class(self):
        return s.AdminOrganizationDetailSerializer if self.action == "retrieve" else s.AdminOrganizationSerializer

    def get_queryset(self):
        qs = Organization.objects.select_related("plan").annotate(
            members_count=sub_count(Membership, "organization"), websites_count=sub_count(Website, "organization"),
            agents_count=sub_count(Agent, "organization"), conversations_count=sub_count(Conversation, "organization"),
        )  # fmt: skip
        if self.action != "list":
            return qs
        r = self.request
        flag = bool_param(r, "is_active")
        if flag is not None:
            qs = qs.filter(is_active=flag)
        plan = r.query_params.get("plan")
        if plan:
            qs = qs.filter(plan__isnull=True) if plan == "none" else qs.filter(plan__code=plan)
        qs = apply_dates(apply_search(qs, r, "name", "slug"), r, "created_at")
        return apply_ordering(qs, r, ("created_at", "name", "conversations_count", "agents_count"), ("-created_at", "pk"))

    @extend_schema(request=s.OrganizationPlanSerializer, responses=s.AdminOrganizationDetailSerializer)
    def partial_update(self, request, *args, **kwargs):
        """Change the organization's plan: `{"plan": "pro"}`, or `{"plan": null}` for no plan (no limits)."""
        org = self.get_object()
        ser = s.OrganizationPlanSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        old = org.plan.code if org.plan_id else None
        org.plan = ser.validated_data["plan"]
        org.save(update_fields=["plan", "updated_at"])
        audit.record(request, f"Changed plan of {org.name}", organization=org, old=old, new=org.plan.code if org.plan_id else None)
        return Response(s.AdminOrganizationDetailSerializer(self.get_object()).data)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return self.partial_update(request, *args, **kwargs)

    def _switch(self, request, active):
        org = self.get_object()
        if org.is_active != active:
            org.is_active = active
            org.save(update_fields=["is_active", "updated_at"])
            audit.record(request, f"{'Unsuspended' if active else 'Suspended'} organization {org.name}", organization=org)
        return Response(s.AdminOrganizationDetailSerializer(self.get_object()).data)

    @extend_schema(request=None, responses=s.AdminOrganizationDetailSerializer)
    @action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        return self._switch(request, False)

    @extend_schema(request=None, responses=s.AdminOrganizationDetailSerializer)
    @action(detail=True, methods=["post"])
    def unsuspend(self, request, pk=None):
        return self._switch(request, True)


class PlanViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, ReadOnly):
    """Subscription plans and their limits (agents, websites, messages_per_month, voice_minutes)."""

    queryset = Plan.objects.all()
    serializer_class = s.AdminPlanSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return Plan.objects.annotate(organizations_count=sub_count(Organization, "plan")).order_by("price_monthly", "code")

    def perform_create(self, serializer):
        plan = serializer.save()
        audit.record(self.request, f"Created plan {plan.code}", plan=plan.code)

    def perform_update(self, serializer):
        plan = serializer.instance
        if "code" in serializer.validated_data and serializer.validated_data["code"] != plan.code:
            raise ValidationError({"code": "A plan's code cannot be changed. Create a new plan instead."})
        if serializer.validated_data.get("is_active") is False and sysconfig.get("default_plan_code") == plan.code:
            raise ValidationError({"is_active": "This is the plan new organizations start on. Choose another default plan first."})
        plan = serializer.save()
        audit.record(self.request, f"Changed plan {plan.code}", plan=plan.code, fields=sorted(serializer.validated_data))

    def perform_destroy(self, plan):
        if Organization.objects.filter(plan=plan).exists():
            raise Conflict("Organizations are on this plan. Move them to another plan, or deactivate the plan instead.")
        if sysconfig.get("default_plan_code") == plan.code:
            raise Conflict("This is the plan new organizations start on. Choose another default plan first.")
        code = plan.code
        plan.delete()
        audit.record(self.request, f"Deleted plan {code}", plan=code)


# =============================================================================== what they built
class WebsiteViewSet(ReadOnly):
    queryset = Website.objects.all()
    serializer_class = s.AdminWebsiteSerializer

    def get_queryset(self):
        qs = Website.objects.select_related("organization").annotate(agents_count=sub_count(Agent, "website"))
        if self.action != "list":
            return qs
        r = self.request
        org = uuid_param(r, "organization")
        if org:
            qs = qs.filter(organization_id=org)
        qs = apply_dates(apply_search(qs, r, "name", "url", "company_name"), r, "created_at")
        return apply_ordering(qs, r, ("created_at", "name"), ("-created_at", "pk"))


class AgentViewSet(ReadOnly):
    """Every agent. Staff can `pause` a live agent (for example after an abuse report); the owner can publish it again."""

    queryset = Agent.objects.all()
    serializer_class = s.AdminAgentSerializer

    def get_queryset(self):
        qs = Agent.objects.select_related("organization", "website").annotate(conversations_count=sub_count(Conversation, "agent"))
        if self.action != "list":
            return qs
        r = self.request
        org = uuid_param(r, "organization")
        if org:
            qs = qs.filter(organization_id=org)
        state = choice_param(r, "status", tuple(v for v, _ in Agent.Status.choices))
        if state:
            qs = qs.filter(status=state)
        kind = choice_param(r, "agent_type", tuple(v for v, _ in Agent.AgentType.choices))
        if kind:
            qs = qs.filter(agent_type=kind)
        qs = apply_dates(apply_search(qs, r, "name", "website__name"), r, "created_at")
        return apply_ordering(qs, r, ("created_at", "name", "conversations_count"), ("-created_at", "pk"))

    @extend_schema(request=None, responses=s.AdminAgentSerializer)
    @action(detail=True, methods=["post"])
    def pause(self, request, pk=None):
        agent = self.get_object()
        lifecycle.change_status(agent.pk, Agent.Status.PAUSED, user=request.user, is_admin=True)
        audit.record(request, f"Paused agent {agent.name}", organization=agent.organization, agent=str(agent.pk))
        return Response(s.AdminAgentSerializer(self.get_object()).data)


class ConversationViewSet(ReadOnly):
    """Conversation metadata only (no messages, no visitor details)."""

    queryset = Conversation.objects.all()
    serializer_class = s.AdminConversationSerializer

    def get_queryset(self):
        qs = Conversation.objects.select_related("organization", "agent").annotate(message_count=sub_count(Message, "conversation"))
        if self.action != "list":
            return qs
        r = self.request
        org, agent = uuid_param(r, "organization"), uuid_param(r, "agent")
        if org:
            qs = qs.filter(organization_id=org)
        if agent:
            qs = qs.filter(agent_id=agent)
        channel = choice_param(r, "channel", tuple(v for v, _ in Conversation.Channel.choices))
        if channel:
            qs = qs.filter(channel=channel)
        state = choice_param(r, "status", tuple(v for v, _ in Conversation.Status.choices))
        if state:
            qs = qs.filter(status=state)
        flag = bool_param(r, "handoff")
        if flag is not None:
            qs = qs.filter(handoff_requested=flag)
        qs = apply_dates(qs, r, "started_at")
        return apply_ordering(qs, r, ("started_at", "duration_seconds", "message_count"), ("-started_at", "pk"))


class ApiKeyViewSet(ReadOnly):
    """Every organization's API keys (never the secret, only the prefix). Staff can revoke one."""

    queryset = APIKey.objects.all()
    serializer_class = s.AdminApiKeySerializer

    def get_queryset(self):
        qs = APIKey.objects.select_related("organization")
        if self.action != "list":
            return qs
        r = self.request
        org = uuid_param(r, "organization")
        if org:
            qs = qs.filter(organization_id=org)
        wanted = choice_param(r, "status", ("active", "revoked"))
        if wanted:
            qs = qs.filter(revoked_at__isnull=(wanted == "active"))
        return apply_search(qs, r, "name", "prefix").order_by("-created_at", "pk")

    @extend_schema(request=None, responses=s.AdminApiKeySerializer)
    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        key = self.get_object()
        if key.revoked_at is None:
            key.revoked_at = timezone.now()
            key.save(update_fields=["revoked_at", "updated_at"])
            audit.record(request, f"Revoked API key {key.prefix}… of {key.organization.name}", organization=key.organization, key=str(key.pk))
        return Response(s.AdminApiKeySerializer(self.get_object()).data)


# =============================================================================== configuration
class ProviderConfigViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, ReadOnly):
    """
    Settings rows for AI providers (kind llm, stt, tts): switch one off, make it the default, rename it, suggest models.
    Secrets (API keys) are never stored here; they are environment variables on the server.
    """

    queryset = ProviderConfig.objects.all()
    serializer_class = s.ProviderConfigSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        qs = ProviderConfig.objects.all()
        kind = choice_param(self.request, "kind", tuple(v for v, _ in ProviderConfig.Kind.choices)) if self.action == "list" else None
        return qs.filter(kind=kind) if kind else qs

    def _save(self, serializer):
        row = serializer.save()
        if row.is_default:  # one default per kind
            ProviderConfig.objects.filter(kind=row.kind).exclude(pk=row.pk).update(is_default=False)
        return row

    def perform_create(self, serializer):
        row = self._save(serializer)
        audit.record(self.request, f"Added provider settings {row.kind}:{row.name}", provider=f"{row.kind}:{row.name}")

    def perform_update(self, serializer):
        row = self._save(serializer)
        audit.record(self.request, f"Changed provider settings {row.kind}:{row.name}", provider=f"{row.kind}:{row.name}", fields=sorted(serializer.validated_data))

    def perform_destroy(self, row):
        label = f"{row.kind}:{row.name}"
        row.delete()
        audit.record(self.request, f"Removed provider settings {label}", provider=label)


class SettingsView(APIView):
    """GET the platform settings; PATCH `{"signups_enabled": false}` to change them."""

    permission_classes = [IsPlatformAdmin]

    @extend_schema(responses=dict)
    def get(self, request):
        return Response({"settings": sysconfig.all_settings()})

    @extend_schema(request=s.SettingChangeSerializer, responses=dict)
    def patch(self, request):
        ser = s.SettingChangeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        for key, value in ser.validated_data.items():
            old = sysconfig.get(key)
            if old != value:
                sysconfig.set_value(key, value, request.user)
                audit.record(request, f"Changed setting {key}", setting=key, old=old, new=value)
        return Response({"settings": sysconfig.all_settings()})


# =============================================================================== watching
class OverviewView(APIView):
    """How big the platform is and how it is doing right now."""

    permission_classes = [IsPlatformAdmin]

    @extend_schema(responses=dict)
    def get(self, request):
        now = timezone.now()
        day = now - timedelta(hours=24)
        month = ranges.resolve(request, now=now)  # same period parameters as analytics; default last 7 days
        agents = dict(Agent.objects.values_list("status").annotate(n=Count("pk")))
        convs = Conversation.objects.filter(started_at__gte=month.start, started_at__lt=month.end)
        usage = Message.objects.filter(role=Message.Role.ASSISTANT, created_at__gte=month.start, created_at__lt=month.end).aggregate(
            replies=Count("pk"), tokens=Sum(F("prompt_tokens") + F("completion_tokens"))
        )
        series = {d: {"date": d.isoformat(), "new_users": 0, "new_organizations": 0, "conversations": 0} for d in month.day_list()}
        for model, field, key in ((User, "date_joined", "new_users"), (Organization, "created_at", "new_organizations"), (Conversation, "started_at", "conversations")):
            rows = model.objects.filter(**{f"{field}__gte": month.start, f"{field}__lt": month.end}).annotate(d=TruncDate(field)).values("d").annotate(n=Count("pk"))
            for row in rows:
                series[row["d"]][key] = row["n"]
        return Response({
            "period": {"from": month.start.date().isoformat(), "to": month.last_day.isoformat(), "days": month.days},
            "users": {"total": User.objects.count(), "active": User.objects.filter(is_active=True).count(), "suspended": User.objects.filter(is_active=False).count()},
            "organizations": {"total": Organization.objects.count(), "suspended": Organization.objects.filter(is_active=False).count()},
            "websites": Website.objects.count(),
            "agents": {"total": sum(agents.values()), "by_status": {k: agents.get(k, 0) for k, _ in Agent.Status.choices}},
            "conversations": {"total": Conversation.objects.count(), "in_period": convs.count(), "calls_in_period": convs.filter(channel="voice").count()},
            "leads": Lead.objects.count(),
            "usage_in_period": {"ai_replies": usage["replies"], "tokens": usage["tokens"] or 0},
            "errors_last_24h": {
                "agent_errors": AgentLog.objects.filter(level="error", created_at__gte=day).count(),
                "platform_errors": PlatformLog.objects.filter(level="error", created_at__gte=day).count(),
            },
            "daily": list(series.values()),
        })  # fmt: skip


class UsageView(APIView):
    """Usage per organization in a period (most AI tokens first): who uses the platform, and how much."""

    permission_classes = [IsPlatformAdmin]

    @extend_schema(parameters=[OpenApiParameter("range", str), OpenApiParameter("date_from", str), OpenApiParameter("date_to", str), OpenApiParameter("limit", int, description="1-100, default 20")], responses=dict)
    def get(self, request):
        period = ranges.resolve(request)
        limit = int_param(request, "limit", 1, 100) or 20
        convs = Conversation.objects.filter(started_at__gte=period.start, started_at__lt=period.end)
        per = {row["organization_id"]: row for row in convs.values("organization_id").annotate(
            conversations=Count("pk"), calls=Count("pk", filter=Q(channel="voice")), call_seconds=Sum("duration_seconds", filter=Q(channel="voice")),
        )}  # fmt: skip
        ai = {row["organization_id"]: row for row in Message.objects.filter(role=Message.Role.ASSISTANT, created_at__gte=period.start, created_at__lt=period.end).values("organization_id").annotate(
            replies=Count("pk"), tokens=Sum(F("prompt_tokens") + F("completion_tokens")),
        )}  # fmt: skip
        leads = dict(Lead.objects.filter(created_at__gte=period.start, created_at__lt=period.end).values_list("organization_id").annotate(n=Count("pk")))
        ids = set(per) | set(ai) | set(leads)
        names = {o.pk: o for o in Organization.objects.filter(pk__in=ids).select_related("plan")}
        rows = []
        for pk in ids:
            org = names.get(pk)
            if org is None:
                continue
            rows.append({
                "organization": {"id": str(pk), "name": org.name, "plan": org.plan.code if org.plan_id else None, "is_active": org.is_active},
                "conversations": per.get(pk, {}).get("conversations", 0), "calls": per.get(pk, {}).get("calls", 0),
                "call_minutes": round((per.get(pk, {}).get("call_seconds") or 0) / 60, 1),
                "ai_replies": ai.get(pk, {}).get("replies", 0), "tokens": ai.get(pk, {}).get("tokens") or 0, "leads": leads.get(pk, 0),
            })  # fmt: skip
        rows.sort(key=lambda r: (-r["tokens"], -r["conversations"], r["organization"]["name"]))
        return Response({
            "period": {"from": period.start.date().isoformat(), "to": period.last_day.isoformat(), "days": period.days},
            "organizations_with_activity": len(rows), "results": rows[:limit],
        })  # fmt: skip


class PlatformLogViewSet(ReadOnly):
    """The platform log: background-job failures and the record of what platform admins changed."""

    queryset = PlatformLog.objects.all()
    serializer_class = s.PlatformLogSerializer

    def get_queryset(self):
        qs = PlatformLog.objects.select_related("organization")
        if self.action != "list":
            return qs
        r = self.request
        level = choice_param(r, "level", tuple(v for v, _ in PlatformLog.Level.choices))
        if level:
            qs = qs.filter(level=level)
        if r.query_params.get("source"):
            qs = qs.filter(source=r.query_params["source"])
        org = uuid_param(r, "organization")
        if org:
            qs = qs.filter(organization_id=org)
        return apply_dates(apply_search(qs, r, "message"), r, "created_at").order_by("-created_at", "pk")


class AgentLogViewSet(ReadOnly):
    """What agents did across all organizations (answers, failures, handoffs ...), newest first."""

    queryset = AgentLog.objects.all()
    serializer_class = s.AdminAgentLogSerializer

    def get_queryset(self):
        qs = AgentLog.objects.select_related("organization", "agent")
        if self.action != "list":
            return qs
        r = self.request
        level = choice_param(r, "level", ("info", "warning", "error"))
        if level:
            qs = qs.filter(level=level)
        if r.query_params.get("event"):
            qs = qs.filter(event=r.query_params["event"])
        org, agent = uuid_param(r, "organization"), uuid_param(r, "agent")
        if org:
            qs = qs.filter(organization_id=org)
        if agent:
            qs = qs.filter(agent_id=agent)
        return apply_dates(qs, r, "created_at").order_by("-created_at", "pk")


class ErrorSummaryView(APIView):
    """What is going wrong, grouped: each kind of error with how often it happened, when last, and one example."""

    permission_classes = [IsPlatformAdmin]

    @extend_schema(parameters=[OpenApiParameter("range", str), OpenApiParameter("date_from", str), OpenApiParameter("date_to", str)], responses=dict)
    def get(self, request):
        period = ranges.resolve(request)
        out = []
        agent_rows = AgentLog.objects.filter(level="error", created_at__gte=period.start, created_at__lt=period.end)
        for row in agent_rows.values("event").annotate(n=Count("pk"), orgs=Count("organization_id", distinct=True), last=Max_("created_at")).order_by("-n"):
            sample = agent_rows.filter(event=row["event"]).order_by("-created_at").values_list("detail", flat=True).first() or {}
            out.append({"kind": "agent", "name": row["event"], "count": row["n"], "organizations": row["orgs"], "last_seen": row["last"], "example": str(sample.get("message", ""))[:300]})
        platform_rows = PlatformLog.objects.filter(level="error", created_at__gte=period.start, created_at__lt=period.end)
        for row in platform_rows.values("source").annotate(n=Count("pk"), orgs=Count("organization_id", distinct=True), last=Max_("created_at")).order_by("-n"):
            sample = platform_rows.filter(source=row["source"]).order_by("-created_at").values_list("message", flat=True).first() or ""
            out.append({"kind": "platform", "name": row["source"], "count": row["n"], "organizations": row["orgs"], "last_seen": row["last"], "example": sample[:300]})
        out.sort(key=lambda e: -e["count"])
        return Response({"period": {"from": period.start.date().isoformat(), "to": period.last_day.isoformat(), "days": period.days}, "total": sum(e["count"] for e in out), "results": out})
