from django.urls import path

from .views import AgentsBreakdownView, DashboardView, OverviewView, QuestionsView, TimeSeriesView

urlpatterns = [
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("analytics/overview/", OverviewView.as_view(), name="analytics-overview"),
    path("analytics/timeseries/", TimeSeriesView.as_view(), name="analytics-timeseries"),
    path("analytics/questions/", QuestionsView.as_view(), name="analytics-questions"),
    path("analytics/agents/", AgentsBreakdownView.as_view(), name="analytics-agents"),
]
