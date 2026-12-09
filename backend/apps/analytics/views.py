from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.conversations.models import Conversation
from apps.core.filters import choice_param, int_param, uuid_param
from apps.core.tenancy import HasOrgRole

from django.utils import timezone

from apps.conversations.serializers import ConversationSerializer

from . import ranges, services

PERIOD_PARAMS = [
    OpenApiParameter("range", str, description="today, 7d (default), 30d or 90d"),
    OpenApiParameter("date_from", str, description="A custom period, e.g. 2026-10-01 (UTC, whole days, at most 366 days)"),
    OpenApiParameter("date_to", str, description="e.g. 2026-10-24; defaults to today"),
    OpenApiParameter("agent", str, description="Only this agent"),
    OpenApiParameter("channel", str, description="widget, playground, voice or api"),
]
CHANNELS = tuple(value for value, _ in Conversation.Channel.choices)


class AnalyticsView(APIView):
    """Read-only reports for the active organization. Any member, including viewers, can read them."""

    permission_classes = [HasOrgRole]
    api_key_scopes = {"GET": "analytics:read"}

    def context(self, request):
        return request.organization, ranges.resolve(request), uuid_param(request, "agent"), choice_param(request, "channel", CHANNELS)


class OverviewView(AnalyticsView):
    @extend_schema(parameters=PERIOD_PARAMS, responses=dict)
    def get(self, request):
        org, period, agent, channel = self.context(request)
        return Response(services.overview(org, period, agent, channel))


class TimeSeriesView(AnalyticsView):
    @extend_schema(parameters=PERIOD_PARAMS, responses=dict)
    def get(self, request):
        org, period, agent, channel = self.context(request)
        return Response({"period": {"from": period.start.date().isoformat(), "to": period.last_day.isoformat(), "days": period.days}, "days": services.timeseries(org, period, agent, channel)})


class QuestionsView(AnalyticsView):
    @extend_schema(parameters=PERIOD_PARAMS + [OpenApiParameter("kind", str, description="top (default) or unanswered"), OpenApiParameter("limit", int, description="1-50, default 10")], responses=dict)
    def get(self, request):
        org, period, agent, channel = self.context(request)
        kind = choice_param(request, "kind", ("top", "unanswered")) or "top"
        limit = int_param(request, "limit", 1, 50) or 10
        return Response({"kind": kind, "period": {"from": period.start.date().isoformat(), "to": period.last_day.isoformat(), "days": period.days}, "results": services.questions(org, period, kind, limit, agent, channel)})


class AgentsBreakdownView(AnalyticsView):
    @extend_schema(parameters=PERIOD_PARAMS[:3] + PERIOD_PARAMS[4:], responses=dict)
    def get(self, request):
        org, period, _agent, channel = self.context(request)
        return Response({"period": {"from": period.start.date().isoformat(), "to": period.last_day.isoformat(), "days": period.days}, "agents": services.by_agent(org, period, channel)})


class DashboardView(AnalyticsView):
    """The dashboard's front page: agent counts, all-time totals, today, this month's AI usage and the newest conversations."""

    @extend_schema(parameters=[OpenApiParameter("recent", int, description="How many recent conversations to include, 1-20 (default 10)")], responses=dict)
    def get(self, request):
        recent = int_param(request, "recent", 1, 20) or 10
        data = services.dashboard(request.organization, timezone.now(), recent)
        data["recent_conversations"] = ConversationSerializer(data["recent_conversations"], many=True).data
        return Response(data)
