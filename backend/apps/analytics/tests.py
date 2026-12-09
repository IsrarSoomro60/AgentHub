from datetime import datetime, time, timedelta, timezone as dt_timezone
from types import SimpleNamespace

from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIRequestFactory

from apps.accounts.models import Organization
from apps.accounts.tests import auth
from apps.agents.models import Agent
from apps.agents.tests import AgentAPITestCase
from apps.conversations.models import Conversation, Lead, Message

from . import ranges, services


def at(day, hour=12):
    return datetime.combine(day, time(hour), tzinfo=dt_timezone.utc)


class RangeTests(AgentAPITestCase):
    NOW = datetime(2026, 10, 24, 15, 30, tzinfo=dt_timezone.utc)

    def resolve(self, **params):
        request = APIRequestFactory().get("/x/", params)
        return ranges.resolve(SimpleNamespace(query_params=request.GET), now=self.NOW)

    def test_presets_end_today_and_include_it(self):
        for name, days in (("today", 1), ("7d", 7), ("30d", 30), ("90d", 90)):
            with self.subTest(name):
                p = self.resolve(range=name)
                self.assertEqual(p.days, days)
                self.assertEqual(p.last_day.isoformat(), "2026-10-24")
        self.assertEqual(self.resolve(range="7d").start, at(datetime(2026, 10, 18).date(), 0))

    def test_the_default_is_seven_days(self):
        self.assertEqual(self.resolve().days, 7)

    def test_a_custom_period_covers_whole_days(self):
        p = self.resolve(date_from="2026-10-01", date_to="2026-10-03")
        self.assertEqual((p.days, p.start, p.end), (3, at(datetime(2026, 10, 1).date(), 0), at(datetime(2026, 10, 4).date(), 0)))
        self.assertEqual(self.resolve(date_from="2026-10-20").last_day.isoformat(), "2026-10-24")  # to defaults to today
        self.assertEqual(self.resolve(date_to="2026-10-10").days, 7)  # from defaults to a week before
        self.assertEqual(self.resolve(date_from="2026-10-05", date_to="2026-10-05").days, 1)

    def test_the_previous_period_has_the_same_length_and_touches_this_one(self):
        p = self.resolve(range="7d")
        before = p.previous()
        self.assertEqual((before.days, before.end), (7, p.start))

    def test_bad_input_is_rejected(self):
        for params in ({"range": "1y"}, {"range": "7d", "date_from": "2026-10-01"}, {"date_from": "2026-10-05", "date_to": "2026-10-01"}, {"date_from": "2025-01-01", "date_to": "2026-10-24"}, {"date_from": "soon"}):
            with self.subTest(params=params):
                with self.assertRaises(ValidationError):
                    self.resolve(**params)

    def test_day_list_is_complete(self):
        self.assertEqual(len(self.resolve(range="30d").day_list()), 30)


class AnalyticsTestCase(AgentAPITestCase):
    def setUp(self):
        super().setUp()
        self.aid = self.ready_agent()
        self.today = timezone.now().astimezone(dt_timezone.utc).date()

    def day(self, ago):
        return self.today - timedelta(days=ago)

    def conv(self, ago=0, *, agent=None, channel="widget", outcome="", rating=None, handoff=False, hour=12, org=None, duration=0, visitor=""):
        c = Conversation.objects.create(
            organization=org or self.org_a, agent_id=agent or self.aid, channel=channel, outcome=outcome, rating=rating, handoff_requested=handoff, duration_seconds=duration, visitor_id=visitor
        )
        Conversation.objects.filter(pk=c.pk).update(started_at=at(self.day(ago), hour))
        c.refresh_from_db()
        return c

    def ask(self, c, question="What are your hours?", answer="We open at nine.", *, sources=True, model="gpt-x", tokens=(10, 5), latency=100, error=""):
        when = c.started_at
        Message.objects.create(organization=c.organization, conversation=c, role="user", content=question)
        m = Message.objects.create(
            organization=c.organization, conversation=c, role="assistant", content=answer, model=model, prompt_tokens=tokens[0], completion_tokens=tokens[1],
            latency_ms=latency, sources=[{"chunk_id": "x"}] if sources else [], error=error,
        )  # fmt: skip
        Message.objects.filter(conversation=c).update(created_at=when)
        return m

    def lead(self, c=None, ago=0, **over):
        lead = Lead.objects.create(organization=self.org_a, agent_id=self.aid, conversation=c, name="Ahmed", email="a@x.com", source="chatbot", **over)
        Lead.objects.filter(pk=lead.pk).update(created_at=at(self.day(ago)))
        return lead

    def get(self, name, expect=200, **params):
        r = self.client.get(reverse(name if name == "dashboard" else f"analytics-{name}"), params)
        self.assertEqual(r.status_code, expect, r.data)
        return r.data


class OverviewTests(AnalyticsTestCase):
    def test_an_empty_period_is_all_zeros_and_no_rates(self):
        t = self.get("overview")["totals"]
        self.assertEqual((t["conversations"], t["leads"], t["handoffs"], t["tokens_used"]), (0, 0, 0, 0))
        for key in ("handoff_rate", "resolution_rate", "lead_conversion_rate", "average_rating", "average_duration_seconds", "unanswered_rate", "average_response_ms"):
            self.assertIsNone(t[key], key)
        self.assertEqual(t["average_messages_per_conversation"], 0)

    def test_totals_add_up(self):
        a = self.conv(0, outcome="lead_captured", rating=5, duration=60)
        self.ask(a); self.ask(a, "Do you ship?", sources=False, tokens=(20, 10), latency=300)  # fmt: skip
        self.lead(a)
        b = self.conv(1, outcome="resolved", rating=3, duration=120)
        self.ask(b)
        c = self.conv(2, outcome="handoff", handoff=True)
        self.ask(c, "I want a person", model="rule:handoff")
        self.conv(3, outcome="abandoned")
        self.conv(4)  # still in progress
        d = self.get("overview")
        t = d["totals"]
        self.assertEqual(t["conversations"], 5)
        self.assertEqual(t["messages_from_visitors"], 4)
        self.assertEqual(t["average_messages_per_conversation"], 0.8)
        self.assertEqual((t["leads"], t["lead_conversion_rate"]), (1, 0.2))
        self.assertEqual((t["handoffs"], t["handoff_rate"]), (1, 0.2))
        self.assertEqual(t["resolution_rate"], 0.5)  # resolved + lead_captured of the four conversations that have an outcome
        self.assertEqual((t["rated_conversations"], t["average_rating"]), (2, 4.0))
        self.assertEqual(t["average_duration_seconds"], 90)
        self.assertEqual((t["answered_questions"], t["unanswered_questions"], t["unanswered_rate"]), (3, 1, 0.3333))
        self.assertEqual(t["tokens_used"], 15 + 30 + 15)
        self.assertEqual(t["average_response_ms"], 167)
        self.assertEqual(d["outcomes"], {"lead_captured": 1, "resolved": 1, "handoff": 1, "abandoned": 1, "in_progress": 1})
        self.assertEqual(d["ratings"], {"3": 1, "5": 1})
        self.assertEqual(d["channels"], {"widget": 5})
        self.assertEqual(d["period"]["days"], 7)

    def test_a_voice_transfer_counts_as_a_handoff_and_a_finished_call_as_resolved(self):
        self.conv(0, channel="voice", outcome="transferred")
        self.conv(0, channel="voice", outcome="completed")
        t = self.get("overview")["totals"]
        self.assertEqual((t["handoffs"], t["resolution_rate"]), (1, 0.5))

    def test_only_the_period_counts_and_the_edges_are_exact(self):
        self.conv(6, hour=0)  # first moment of the first day
        self.conv(7, hour=23)  # the day before
        self.conv(0, hour=23)  # last day, late
        Conversation.objects.filter(pk=self.conv(0).pk).update(started_at=at(self.day(-1), 0))  # the very first moment of tomorrow
        self.conv(-1)  # tomorrow noon
        t = self.get("overview", range="7d")["totals"]
        self.assertEqual(t["conversations"], 2)
        self.assertEqual(self.get("overview", range="today")["totals"]["conversations"], 1)

    def test_the_previous_period_is_reported_for_comparison(self):
        self.conv(0); self.conv(1)  # fmt: skip
        self.conv(8, rating=2); self.conv(9); self.conv(10)  # fmt: skip
        self.lead(None, ago=9)
        d = self.get("overview", range="7d")
        self.assertEqual((d["previous"]["conversations"], d["previous"]["leads"], d["previous"]["average_rating"]), (3, 1, 2.0))
        self.assertEqual(d["totals"]["conversations"], 2)

    def test_agent_and_channel_filters(self):
        other = self.make(name="Second").data["id"]
        self.conv(0); self.conv(0, channel="voice"); self.conv(0, agent=other)  # fmt: skip
        self.assertEqual(self.get("overview")["totals"]["conversations"], 3)
        self.assertEqual(self.get("overview", agent=other)["totals"]["conversations"], 1)
        self.assertEqual(self.get("overview", channel="voice")["totals"]["conversations"], 1)
        self.assertEqual(self.get("overview", agent=other, channel="voice")["totals"]["conversations"], 0)

    def test_leads_follow_the_channel_filter_and_hand_added_ones_have_none(self):
        v = self.conv(0, channel="voice")
        self.lead(v); self.lead(None)  # fmt: skip
        self.assertEqual(self.get("overview")["totals"]["leads"], 2)
        self.assertEqual(self.get("overview", channel="voice")["totals"]["leads"], 1)
        self.assertEqual(self.get("overview", channel="widget")["totals"]["leads"], 0)

    def test_a_lead_in_a_chat_counts_once_for_conversion(self):
        c = self.conv(0)
        self.lead(c); self.lead(c)  # fmt: skip
        t = self.get("overview")["totals"]
        self.assertEqual((t["leads"], t["lead_conversion_rate"]), (2, 1.0))

    def test_failed_replies_and_canned_replies_are_not_answers(self):
        c = self.conv(0)
        self.ask(c, error="provider down", sources=False)
        self.ask(c, "my name is x", model="rule:lead", sources=False)
        t = self.get("overview")["totals"]
        self.assertEqual((t["answered_questions"], t["unanswered_questions"]), (0, 0))

    def test_validation(self):
        for params in ({"range": "x"}, {"agent": "nope"}, {"channel": "fax"}, {"date_from": "2026-13-45"}):
            with self.subTest(params=params):
                self.get("overview", expect=400, **params)


class AccessTests(AnalyticsTestCase):
    def test_other_organizations_are_invisible(self):
        beta = Organization.objects.get(name="Beta")
        mine = self.conv(0, outcome="resolved"); self.ask(mine)  # fmt: skip
        auth(self.client, self.b["tokens"])
        for name in ("overview", "timeseries", "questions", "agents"):
            self.get(name)
        self.assertEqual(self.get("overview")["totals"]["conversations"], 0)
        self.assertEqual(self.get("questions")["results"], [])
        self.assertEqual(self.get("agents")["agents"], [])
        self.assertEqual(self.get("overview", agent=self.aid)["totals"]["conversations"], 0)  # naming someone else's agent shows nothing
        site = self.client.post(reverse("website-list"), {"name": "B", "url": "https://b.com"}, format="json").data["id"]
        beta_agent = self.client.post(reverse("agent-list"), {"website": site, "name": "Beta bot"}, format="json").data["id"]
        Lead.objects.create(organization=beta, agent_id=beta_agent, name="Beta lead", email="b@b.com")
        Conversation.objects.create(organization=beta, agent_id=beta_agent, channel="widget")
        self.assertEqual(self.get("overview")["totals"]["leads"], 1)
        auth(self.client, self.a["tokens"])
        a_totals = self.get("overview")["totals"]
        self.assertEqual((a_totals["leads"], a_totals["conversations"]), (0, 1))
        self.assertEqual(sum(d["leads"] for d in self.get("timeseries")["days"]), 0)
        self.assertEqual([r["agent_name"] for r in self.get("agents")["agents"]], ["Support Bot"])

    def test_viewers_can_read_and_strangers_cannot(self):
        self.login("viewer@a.com", "viewer")
        for name in ("overview", "timeseries", "questions", "agents"):
            self.get(name)
        self.client.credentials()
        for name in ("overview", "timeseries", "questions", "agents"):
            self.assertEqual(self.client.get(reverse(f"analytics-{name}")).status_code, 401)

    def test_read_only(self):
        self.assertEqual(self.client.post(reverse("analytics-overview"), {}, format="json").status_code, 405)


class TimeSeriesTests(AnalyticsTestCase):
    def test_every_day_is_present_in_order_with_zeros(self):
        days = self.get("timeseries", range="7d")["days"]
        self.assertEqual(len(days), 7)
        self.assertEqual([d["date"] for d in days], [self.day(i).isoformat() for i in range(6, -1, -1)])
        self.assertTrue(all((d["conversations"], d["messages"], d["leads"], d["handoffs"]) == (0, 0, 0, 0) for d in days))

    def test_counts_land_on_the_right_day(self):
        a = self.conv(0); self.ask(a); self.ask(a, "Another?")  # fmt: skip
        b = self.conv(2, handoff=True); self.ask(b)  # fmt: skip
        self.conv(2); self.lead(None, ago=3)  # fmt: skip
        by = {d["date"]: d for d in self.get("timeseries", range="7d")["days"]}
        self.assertEqual(by[self.day(0).isoformat()]["conversations"], 1)
        self.assertEqual(by[self.day(0).isoformat()]["messages"], 2)
        self.assertEqual((by[self.day(2).isoformat()]["conversations"], by[self.day(2).isoformat()]["handoffs"]), (2, 1))
        self.assertEqual(by[self.day(3).isoformat()]["leads"], 1)
        self.assertEqual(sum(d["conversations"] for d in by.values()), 3)

    def test_the_series_matches_the_overview_totals(self):
        for ago in (0, 1, 1, 4):
            self.ask(self.conv(ago))
        self.lead(None, ago=1)
        series = self.get("timeseries", range="7d")["days"]
        totals = self.get("overview", range="7d")["totals"]
        self.assertEqual(sum(d["conversations"] for d in series), totals["conversations"])
        self.assertEqual(sum(d["messages"] for d in series), totals["messages_from_visitors"])
        self.assertEqual(sum(d["leads"] for d in series), totals["leads"])

    def test_custom_period_and_the_late_night_chat(self):
        c = self.conv(1, hour=23)
        Message.objects.create(organization=self.org_a, conversation=c, role="user", content="after midnight")
        Message.objects.filter(conversation=c).update(created_at=at(self.day(0), 0))  # the chat ran past midnight
        series = self.get("timeseries", date_from=self.day(1).isoformat(), date_to=self.day(1).isoformat())
        self.assertEqual(len(series["days"]), 1)  # a message outside the period's days is not a hole in the chart
        self.assertEqual(series["days"][0]["conversations"], 1)

    def test_a_long_period_works(self):
        d = self.get("timeseries", range="90d")
        self.assertEqual(len(d["days"]), 90)


class QuestionTests(AnalyticsTestCase):
    def test_top_questions_group_by_meaning_not_punctuation(self):
        for text in ("What are your hours?", "what are your hours", "  What are   your hours??  "):
            self.ask(self.conv(0), text)
        self.ask(self.conv(0), "Where are you?")
        rows = self.get("questions")["results"]
        self.assertEqual([(r["question"] is not None, r["count"]) for r in rows], [(True, 3), (True, 1)])
        self.assertEqual(rows[0]["question"].lower().strip("? ").split(), "what are your hours".split())
        self.assertEqual(rows[0]["agents"], ["Support Bot"])
        self.assertEqual(self.get("questions")["kind"], "top")

    def test_ties_show_the_most_recent_first(self):
        old = self.conv(3); self.ask(old, "Old question")  # fmt: skip
        new = self.conv(0); self.ask(new, "New question")  # fmt: skip
        self.assertEqual([r["question"] for r in self.get("questions")["results"]], ["New question", "Old question"])

    def test_answers_to_lead_questions_are_not_questions(self):
        c = self.conv(0)
        self.ask(c, "my name is Sara", model="rule:lead", sources=False)
        self.ask(c, "yes please", model="rule:lead", sources=False)
        self.ask(c, "I want a person", model="rule:handoff", sources=False)
        self.assertEqual(self.get("questions")["results"], [])

    def test_unanswered_lists_only_what_found_no_knowledge(self):
        self.ask(self.conv(0), "Do you sell phones?", "I don't have that information yet.", sources=False)
        self.ask(self.conv(1), "Do you sell phones?", "I don't have that information yet.", sources=False)
        self.ask(self.conv(1), "What are your hours?")
        un = self.get("questions", kind="unanswered")["results"]
        self.assertEqual([(r["question"], r["count"]) for r in un], [("Do you sell phones?", 2)])
        self.assertEqual(len(self.get("questions", kind="top")["results"]), 2)

    def test_each_answer_is_paired_with_its_own_question(self):
        c = self.conv(0)
        m1 = self.ask(c, "First question")
        Message.objects.filter(pk=m1.pk).update(created_at=at(self.day(0), 12))
        later = Message.objects.create(organization=self.org_a, conversation=c, role="user", content="Second question")
        reply = Message.objects.create(organization=self.org_a, conversation=c, role="assistant", content="none", model="gpt-x", sources=[])
        Message.objects.filter(pk=later.pk).update(created_at=at(self.day(0), 13))
        Message.objects.filter(pk=reply.pk).update(created_at=at(self.day(0), 13))
        self.assertEqual([r["question"] for r in self.get("questions", kind="unanswered")["results"]], ["Second question"])

    def test_limit_period_and_filters(self):
        for i in range(5):
            self.ask(self.conv(0), f"Question number {i}")
        self.ask(self.conv(20), "Ancient question")
        self.assertEqual(len(self.get("questions", limit=3)["results"]), 3)
        self.assertEqual(len(self.get("questions", limit=50)["results"]), 5)
        self.assertEqual(len(self.get("questions", range="30d")["results"]), 6)
        other = self.make(name="Second").data["id"]
        self.ask(self.conv(0, agent=other), "Only on the second agent")
        self.assertEqual([r["question"] for r in self.get("questions", agent=other)["results"]], ["Only on the second agent"])
        self.ask(self.conv(0, channel="voice"), "Spoken question")
        self.assertEqual([r["question"] for r in self.get("questions", channel="voice")["results"]], ["Spoken question"])

    def test_validation_and_long_questions(self):
        for params in ({"kind": "best"}, {"limit": 0}, {"limit": 51}, {"limit": "many"}):
            with self.subTest(params=params):
                self.get("questions", expect=400, **params)
        self.ask(self.conv(0), "x " * 400)
        self.assertLessEqual(len(self.get("questions")["results"][0]["question"]), 300)

    def test_normalize(self):
        self.assertEqual(services.normalize("  Héllo,   WORLD!! "), "héllo world")
        self.assertEqual(services.normalize("?!"), "")


class AgentBreakdownTests(AnalyticsTestCase):
    def test_one_row_per_agent_with_its_own_numbers(self):
        other = self.make(name="Second").data["id"]
        a = self.conv(0, outcome="lead_captured", rating=4); self.ask(a); self.ask(a, "?", sources=False)  # fmt: skip
        self.lead(a)
        self.conv(1, outcome="handoff", handoff=True)
        self.conv(0, agent=other, outcome="resolved")
        rows = {r["agent_name"]: r for r in self.get("agents")["agents"]}
        mine, second = rows["Support Bot"], rows["Second"]
        self.assertEqual((mine["conversations"], mine["leads"], mine["handoffs"], mine["average_rating"], mine["unanswered_rate"]), (2, 1, 1, 4.0, 0.5))
        self.assertEqual(mine["resolution_rate"], 0.5)
        self.assertEqual((second["conversations"], second["leads"], second["unanswered_rate"], second["average_rating"]), (1, 0, None, None))
        self.assertEqual(self.get("agents")["agents"][0]["agent_name"], "Support Bot")  # busiest first

    def test_agents_without_conversations_in_the_period_are_left_out(self):
        self.conv(30)
        self.assertEqual(self.get("agents", range="7d")["agents"], [])
        self.assertEqual(len(self.get("agents", range="90d")["agents"]), 1)

    def test_channel_filter(self):
        self.conv(0, channel="voice"); self.conv(0)  # fmt: skip
        self.assertEqual(self.get("agents", channel="voice")["agents"][0]["conversations"], 1)


class ExtraMetricTests(AnalyticsTestCase):
    def test_unique_users_count_people_not_conversations_and_ignore_unknowns(self):
        for visitor in ("v1" * 12, "v1" * 12, "v2" * 12, ""):
            self.conv(0, visitor=visitor)
        t = self.get("overview")["totals"]
        self.assertEqual((t["conversations"], t["unique_users"]), (4, 2))
        self.conv(30, visitor="v3" * 12)  # outside the period
        self.assertEqual(self.get("overview")["totals"]["unique_users"], 2)
        self.assertEqual(self.get("overview", range="90d")["totals"]["unique_users"], 3)

    def test_calls_and_call_duration_only_count_voice(self):
        self.conv(0, channel="voice", duration=60); self.conv(1, channel="voice", duration=180); self.conv(1, channel="voice")  # fmt: skip
        self.conv(0, duration=999)  # a chat's duration is not call time
        t = self.get("overview")["totals"]
        self.assertEqual((t["calls"], t["total_call_seconds"], t["average_call_seconds"]), (3, 240, 120))
        self.assertEqual(self.get("overview", channel="widget")["totals"]["calls"], 0)
        self.assertEqual(self.get("overview", channel="widget")["totals"]["average_call_seconds"], None)

    def test_no_calls_means_no_average(self):
        self.conv(0)
        t = self.get("overview")["totals"]
        self.assertEqual((t["calls"], t["total_call_seconds"], t["average_call_seconds"]), (0, 0, None))

    def test_conversion_events_are_conversations_that_produced_a_lead(self):
        a, b = self.conv(0), self.conv(0)
        self.lead(a); self.lead(a); self.lead(None)  # fmt: skip
        t = self.get("overview")["totals"]
        self.assertEqual((t["leads"], t["conversion_events"]), (3, 1))
        self.assertEqual(b.pk is not None, True)

    def test_calls_per_day_in_the_series_match_the_overview(self):
        self.conv(0, channel="voice"); self.conv(2, channel="voice"); self.conv(2)  # fmt: skip
        d = self.get("timeseries")["days"]
        by = {x["date"]: x for x in d}
        self.assertEqual((by[self.day(2).isoformat()]["calls"], by[self.day(2).isoformat()]["conversations"]), (1, 2))
        self.assertEqual(sum(x["calls"] for x in d), self.get("overview")["totals"]["calls"])


class DashboardTests(AnalyticsTestCase):
    def test_a_new_organization_sees_zeros_and_every_status(self):
        Agent.objects.all().delete()
        d = self.get("dashboard")
        self.assertEqual(d["agents"]["total"], 0)
        self.assertEqual(set(d["agents"]["by_status"]), {"draft", "testing", "published", "paused", "archived"})
        self.assertEqual(set(d["agents"]["by_type"]), {"chatbot", "voice", "conversational"})
        self.assertEqual(d["totals"], {"conversations": 0, "calls": 0, "leads": 0, "handoffs": 0})
        self.assertEqual((d["today"], d["recent_conversations"], d["usage"]["tokens"], d["usage"]["ai_replies"]), ({"conversations": 0, "leads": 0}, [], 0, 0))

    def test_agent_counts_by_status_and_type(self):
        voice = self.make(name="Caller", agent_type="voice").data["id"]
        self.client.post(reverse("agent-publish", args=[self.aid]))
        Agent.objects.filter(pk=voice).update(status="paused")
        self.make(name="Third")
        a = self.get("dashboard")["agents"]
        self.assertEqual(a["total"], 3)
        self.assertEqual(a["active"], 1)  # active means published, not paused or draft
        self.assertEqual((a["by_status"]["published"], a["by_status"]["paused"], a["by_status"]["draft"]), (1, 1, 1))
        self.assertEqual((a["by_type"]["chatbot"], a["by_type"]["voice"]), (2, 1))

    def test_other_organizations_agents_are_not_counted(self):
        self.lead(None)
        auth(self.client, self.b["tokens"])
        d = self.get("dashboard")
        self.assertEqual(d["agents"]["total"], 0)
        self.assertEqual(d["totals"]["leads"], 0)

    def test_totals_today_and_usage(self):
        a = self.conv(0, channel="voice", handoff=True); self.ask(a, tokens=(10, 5))  # fmt: skip
        b = self.conv(0); self.ask(b, tokens=(20, 10)); self.lead(b)  # fmt: skip
        old = self.conv(40); self.ask(old, tokens=(100, 100)); self.lead(old, ago=40)  # fmt: skip
        self.conv(1); self.lead(None, ago=1)  # yesterday: in the totals, not in "today"  # fmt: skip
        d = self.get("dashboard")
        self.assertEqual(d["totals"], {"conversations": 4, "calls": 1, "leads": 3, "handoffs": 1})
        self.assertEqual(d["today"], {"conversations": 2, "leads": 1})
        month_start = self.today.replace(day=1)
        in_month = [x for x in (a, b, old) if x.started_at.date() >= month_start]
        self.assertEqual(d["usage"]["month_start"], month_start.isoformat())
        self.assertEqual(d["usage"]["ai_replies"], len(in_month))
        self.assertEqual(d["usage"]["tokens"], sum({a.pk: 15, b.pk: 30, old.pk: 200}[x.pk] for x in in_month))

    def test_usage_starts_at_the_first_of_the_month(self):
        first = self.today.replace(day=1)
        c = self.conv(0); self.ask(c, tokens=(7, 3))  # fmt: skip
        Message.objects.filter(conversation=c).update(created_at=at(first, 0))
        before = self.conv(0); self.ask(before, tokens=(1000, 1000))  # fmt: skip
        Message.objects.filter(conversation=before).update(created_at=at(first - timedelta(days=1), 23))
        u = self.get("dashboard")["usage"]
        self.assertEqual((u["ai_replies"], u["tokens"]), (1, 10))

    def test_recent_conversations_are_newest_first_with_a_preview(self):
        for ago, text in ((3, "Oldest"), (1, "Middle"), (0, "Newest")):
            self.ask(self.conv(ago), text)
        rows = self.get("dashboard")["recent_conversations"]
        self.assertEqual([r["first_question"] for r in rows], ["Newest", "Middle", "Oldest"])
        self.assertEqual((rows[0]["agent_name"], rows[0]["channel"], rows[0]["message_count"]), ("Support Bot", "widget", 2))
        self.assertEqual(len(self.get("dashboard", recent=2)["recent_conversations"]), 2)

    def test_recent_never_shows_other_organizations(self):
        beta = Organization.objects.get(name="Beta")
        auth(self.client, self.b["tokens"])
        site = self.client.post(reverse("website-list"), {"name": "B", "url": "https://b.com"}, format="json").data["id"]
        beta_agent = self.client.post(reverse("agent-list"), {"website": site, "name": "Beta bot"}, format="json").data["id"]
        Conversation.objects.create(organization=beta, agent_id=beta_agent, channel="widget")
        auth(self.client, self.a["tokens"])
        self.conv(0)
        d = self.get("dashboard")
        self.assertEqual((len(d["recent_conversations"]), d["totals"]["conversations"]), (1, 1))

    def test_validation_and_access(self):
        for value in (0, 21, "lots"):
            self.get("dashboard", expect=400, recent=value)
        self.assertEqual(self.client.post(reverse("dashboard"), {}, format="json").status_code, 405)
        self.login("viewer@a.com", "viewer")
        self.get("dashboard")
        self.assertEqual(self.client.post(reverse("dashboard"), {}, format="json").status_code, 403)
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 401)
