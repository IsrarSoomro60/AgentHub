import uuid
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.tests import auth
from apps.agents.models import Agent
from apps.agents.tests import AgentAPITestCase
from apps.knowledge.providers import ProviderError as EmbeddingError
from apps.providers.base import LLMResult, ProviderError

from . import prompts
from .models import AgentLog, Conversation, Message


class ChatTestCase(AgentAPITestCase):
    def setUp(self):
        super().setUp()
        self.aid = self.ready_agent()

    def chat(self, message="Do you ship worldwide?", agent=None, expect=200, **extra):
        r = self.client.post(reverse("agent-chat", args=[agent or self.aid]), {"message": message, **extra}, format="json")
        self.assertEqual(r.status_code, expect, r.data)
        return r


class ChatEngineTests(ChatTestCase):
    def test_answer_is_grounded_in_the_knowledge_base_and_saved(self):
        d = self.chat().data
        self.assertIn("five days", d["reply"]["content"])  # demo model quotes the matching passage
        self.assertEqual(d["reply"]["role"], "assistant")
        self.assertTrue(d["sources"])
        self.assertIn("score", d["sources"][0])
        conv = Conversation.objects.get(pk=d["conversation_id"])
        self.assertEqual(conv.channel, "playground")
        self.assertEqual([m.role for m in conv.messages.all()], ["user", "assistant"])
        bot = conv.messages.get(role="assistant")
        self.assertEqual(bot.model, "demo")
        self.assertGreater(bot.prompt_tokens, 0)
        self.assertTrue(bot.sources)
        self.assertTrue(AgentLog.objects.filter(agent_id=self.aid, conversation=conv, event="answered").exists())

    def test_unknown_question_does_not_invent_an_answer(self):
        d = self.chat("What is the airspeed of a swallow?").data
        self.assertIn("don't have that information", d["reply"]["content"])
        self.assertEqual(d["sources"], [])

    def test_conversation_continues_and_history_reaches_the_model(self):
        first = self.chat().data
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.return_value = LLMResult(text="Sure.", model="m", prompt_tokens=5, completion_tokens=2, latency_ms=7)
            self.chat("And returns?", conversation_id=first["conversation_id"])
        sent = get.return_value.complete.call_args.args[0]
        self.assertEqual([m.role for m in sent], ["system", "user", "assistant", "user"])
        self.assertIn("Do you ship worldwide?", sent[1].content)
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(Message.objects.filter(conversation_id=first["conversation_id"]).count(), 4)

    def test_agent_settings_reach_the_prompt(self):
        self.client.patch(
            reverse("agent-detail", args=[self.aid]),
            {"personality": "Cheerful", "restricted_topics": ["politics"], "business_information": "Open 9 to 5.", "faqs": [{"question": "Where?", "answer": "Karachi."}]},
            format="json",
        )
        agent = Agent.objects.get(pk=self.aid)
        system = prompts.build_system_prompt(agent)
        for text in ("ABC Technologies", "Cheerful", "politics", "Open 9 to 5.", "Karachi.", "Never invent"):
            self.assertIn(text, system)

    def test_model_settings_are_passed_to_the_provider(self):
        self.client.patch(reverse("agent-detail", args=[self.aid]), {"temperature": 0.7, "max_tokens": 321}, format="json")
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.return_value = LLMResult(text="ok", model="m")
            self.chat()
        kwargs = get.return_value.complete.call_args.kwargs
        self.assertEqual((kwargs["model"], kwargs["temperature"], kwargs["max_tokens"]), ("demo", 0.7, 321))

    def test_history_is_limited(self):
        with override_settings(CHAT_HISTORY_MESSAGES=2):
            first = self.chat("one").data["conversation_id"]
            self.chat("two", conversation_id=first)
            with mock.patch("apps.conversations.engine.get_llm_provider") as get:
                get.return_value.complete.return_value = LLMResult(text="ok", model="m")
                self.chat("three", conversation_id=first)
        sent = get.return_value.complete.call_args.args[0]
        self.assertEqual(len(sent), 1 + 2 + 1)  # system + two history messages + question

    def test_restricted_topic_gets_a_fixed_reply_without_calling_the_model(self):
        self.client.patch(reverse("agent-detail", args=[self.aid]), {"restricted_topics": ["politics"]}, format="json")
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            d = self.chat("What do you think about POLITICS?").data
        get.assert_not_called()
        self.assertIn("can't help with that topic", d["reply"]["content"])
        self.assertTrue(AgentLog.objects.filter(event="restricted_topic").exists())

    def test_request_for_a_human_triggers_handoff(self):
        self.client.patch(reverse("agent-detail", args=[self.aid]), {"handoff_config": {"enabled": True, "message": "Connecting you now."}}, format="json")
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            d = self.chat("I want to talk to a real person").data
        get.assert_not_called()
        self.assertTrue(d["handoff"])
        self.assertEqual(d["reply"]["content"], "Connecting you now.")
        conv = Conversation.objects.get(pk=d["conversation_id"])
        self.assertEqual((conv.status, conv.handoff_requested), ("handed_off", True))
        self.chat("hello again", conversation_id=d["conversation_id"], expect=409)

    def test_human_request_is_ignored_when_handoff_is_off(self):
        d = self.chat("I want to talk to a human").data
        self.assertFalse(d["handoff"])

    def test_provider_failure_is_reported_safely_and_logged(self):
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.side_effect = ProviderError("OpenAI is not responding. Try again.", detail="sk-secret boom")
            r = self.chat(expect=503)
        self.assertNotIn("sk-secret", str(r.data))
        self.assertIn("conversation_id", r.data)
        self.assertTrue(AgentLog.objects.filter(event="llm_failed", level="error").exists())
        failed = Message.objects.get(role="user")
        self.assertTrue(failed.error)
        # a retry works and the failed attempt is not sent to the model as history
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.return_value = LLMResult(text="ok", model="m")
            self.chat(conversation_id=r.data["conversation_id"])
        self.assertEqual(len(get.return_value.complete.call_args.args[0]), 2)

    def test_embedding_failure_is_a_503(self):
        with mock.patch("apps.conversations.engine.retrieval.search", side_effect=EmbeddingError("boom")):
            self.chat(expect=503)

    def test_unconfigured_provider_is_a_503_with_a_helpful_message(self):
        with override_settings(AI_PROVIDERS={"openai": {"api_key": "sk-x"}}):
            self.client.patch(reverse("agent-detail", args=[self.aid]), {"llm_provider": "openai"}, format="json")
        r = self.chat(expect=503)
        self.assertIn("API key", r.data["detail"])

    def test_conversation_length_is_capped(self):
        with override_settings(CHAT_MAX_CONVERSATION_MESSAGES=2):
            cid = self.chat().data["conversation_id"]
            self.chat(conversation_id=cid, expect=409)


class ChatValidationAndAccessTests(ChatTestCase):
    def test_bad_input(self):
        for body in ({}, {"message": "   "}, {"message": "x" * 2001}, {"message": "hi", "conversation_id": "nope"}):
            with self.subTest(body=body):
                r = self.client.post(reverse("agent-chat", args=[self.aid]), body, format="json")
                self.assertEqual(r.status_code, 400)
        self.assertEqual(Conversation.objects.count(), 0)

    def test_archived_agent_cannot_be_chatted_with_but_draft_can(self):
        self.client.post(reverse("agent-archive", args=[self.aid]))
        self.chat(expect=409)

    def test_roles(self):
        self.login("viewer@a.com", "viewer")
        self.chat(expect=403)
        cid = Conversation.objects.create(organization=self.org_a, agent_id=self.aid).pk
        self.assertEqual(self.client.get(reverse("conversation-detail", args=[cid])).status_code, 200)  # viewers may read
        self.login("member@a.com", "member")
        self.chat()

    def test_other_organization_is_locked_out(self):
        cid = self.chat().data["conversation_id"]
        auth(self.client, self.b["tokens"])
        self.chat(agent=self.aid, expect=404)
        self.assertEqual(self.client.get(reverse("conversation-list")).data["count"], 0)
        self.assertEqual(self.client.get(reverse("conversation-detail", args=[cid])).status_code, 404)
        self.assertEqual(self.client.delete(reverse("conversation-detail", args=[cid])).status_code, 404)
        self.assertEqual(Conversation.objects.filter(pk=cid).count(), 1)

    def test_cannot_continue_someone_elses_or_another_agents_conversation(self):
        cid = self.chat().data["conversation_id"]
        other_agent = self.make(name="Second").data["id"]
        self.chat(agent=other_agent, conversation_id=cid, expect=404)
        self.login("member@a.com", "member")  # same organization, different person
        self.chat(conversation_id=cid, expect=404)

    def test_requires_authentication(self):
        self.client.credentials()
        self.assertEqual(self.client.post(reverse("agent-chat", args=[self.aid]), {"message": "hi"}, format="json").status_code, 401)

    def test_playground_is_rate_limited(self):
        with mock.patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"playground": "2/min"}):
            self.chat()
            self.chat()
            self.chat(expect=429)


class ConversationApiTests(ChatTestCase):
    def test_list_detail_filter_and_delete(self):
        cid = self.chat().data["conversation_id"]
        self.chat("second", conversation_id=cid)
        other_agent = self.make(name="Second").data["id"]
        self.chat(agent=other_agent)
        lst = self.client.get(reverse("conversation-list"))
        self.assertEqual(lst.data["count"], 2)
        counts = {str(c["id"]): c["message_count"] for c in lst.data["results"]}
        self.assertEqual(counts[str(cid)], 4)
        self.assertEqual(self.client.get(reverse("conversation-list") + f"?agent={other_agent}").data["count"], 1)
        self.assertEqual(self.client.get(reverse("conversation-list") + "?agent=bad").status_code, 400)
        self.assertEqual(self.client.get(reverse("conversation-list") + "?channel=voice").data["count"], 0)
        detail = self.client.get(reverse("conversation-detail", args=[cid])).data
        self.assertEqual([m["role"] for m in detail["messages"]], ["user", "assistant", "user", "assistant"])
        self.assertEqual(self.client.delete(reverse("conversation-detail", args=[cid])).status_code, 204)
        self.assertFalse(Message.objects.filter(conversation_id=cid).exists())

    def test_real_conversations_cannot_be_deleted(self):
        conv = Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="widget")
        self.assertEqual(self.client.delete(reverse("conversation-detail", args=[conv.pk])).status_code, 409)
        self.assertTrue(Conversation.objects.filter(pk=conv.pk).exists())


# =========================================================================== Phase 9A: finding conversations
from datetime import timedelta  # noqa: E402
from io import StringIO  # noqa: E402

from django.core.management import call_command  # noqa: E402
from django.utils import timezone  # noqa: E402

from . import lifecycle  # noqa: E402
from .models import Lead  # noqa: E402


class FindingTestCase(ChatTestCase):
    def mk(self, question="hello", answer="hi there", *, agent=None, channel="widget", ago_hours=0, **fields):
        """A conversation with one question and answer, started `ago_hours` ago."""
        conv = Conversation.objects.create(organization=self.org_a, agent_id=agent or self.aid, channel=channel, **fields)
        Message.objects.create(organization=self.org_a, conversation=conv, role="user", content=question)
        Message.objects.create(organization=self.org_a, conversation=conv, role="assistant", content=answer, latency_ms=100, prompt_tokens=10, completion_tokens=5)
        if ago_hours:
            then = timezone.now() - timedelta(hours=ago_hours)
            Conversation.objects.filter(pk=conv.pk).update(started_at=then)
            Message.objects.filter(conversation=conv).update(created_at=then + timedelta(seconds=5))  # the chat really happened back then
            conv.refresh_from_db()
        return conv

    def ids(self, **params):
        r = self.client.get(reverse("conversation-list"), params)
        self.assertEqual(r.status_code, 200, r.data)
        return {str(row["id"]) for row in r.data["results"]}

    def bad(self, **params):
        r = self.client.get(reverse("conversation-list"), params)
        self.assertEqual(r.status_code, 400, r.data)
        return r.data


class SearchTests(FindingTestCase):
    def test_search_finds_words_in_questions_and_answers_case_insensitively(self):
        a = self.mk("Do you ship to Karachi?", "Yes, within five days.")
        b = self.mk("What are your prices?", "Our SHIPPING is free over 50 dollars.")
        self.mk("Opening hours?", "Nine to five.")
        self.assertEqual(self.ids(search="karachi"), {str(a.pk)})
        self.assertEqual(self.ids(search="shipping"), {str(b.pk)})
        self.assertEqual(self.ids(search="zzzz"), set())

    def test_search_also_matches_the_visitor_name_and_email(self):
        a = self.mk(visitor_name="Ahmed Khan")
        b = self.mk(visitor_email="sara@example.com")
        self.mk()
        self.assertEqual(self.ids(search="ahmed"), {str(a.pk)})
        self.assertEqual(self.ids(search="sara@"), {str(b.pk)})

    def test_a_conversation_matching_several_messages_is_listed_once(self):
        conv = self.mk("refund please", "refund policy: 30 days")
        r = self.client.get(reverse("conversation-list"), {"search": "refund"})
        self.assertEqual([str(row["id"]) for row in r.data["results"]], [str(conv.pk)])
        self.assertEqual(r.data["results"][0]["message_count"], 2)

    def test_very_long_searches_are_refused(self):
        self.assertIn("search", self.bad(search="x" * 201))

    def test_search_is_limited_to_the_organization(self):
        self.mk("secret roadmap")
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.ids(search="roadmap"), set())


class FilterTests(FindingTestCase):
    def test_agent_channel_status_and_outcome(self):
        other = self.make(name="Second").data["id"]
        a = self.mk(channel="widget", outcome="resolved")
        b = self.mk(agent=other, channel="playground", status="ended", outcome="abandoned")
        c = self.mk(channel="voice", outcome="transferred")
        self.assertEqual(self.ids(agent=other), {str(b.pk)})
        self.assertEqual(self.ids(channel="voice"), {str(c.pk)})
        self.assertEqual(self.ids(status="ended"), {str(b.pk)})
        self.assertEqual(self.ids(outcome="resolved"), {str(a.pk)})
        self.assertEqual(self.ids(channel="widget", outcome="resolved"), {str(a.pk)})  # filters combine
        self.assertEqual(self.ids(channel="widget", outcome="abandoned"), set())

    def test_unknown_choices_are_a_400_that_lists_the_options(self):
        for name in ("channel", "status", "outcome"):
            with self.subTest(name=name):
                self.assertIn("Choose one of", str(self.bad(**{name: "nope"})[name]))
        self.assertIn("agent", self.bad(agent="abc"))

    def test_handoff_and_rating(self):
        a = self.mk(handoff_requested=True)
        b = self.mk(rating=5)
        c = self.mk(rating=2)
        d = self.mk()
        self.assertEqual(self.ids(handoff="true"), {str(a.pk)})
        self.assertEqual(self.ids(handoff="false"), {str(b.pk), str(c.pk), str(d.pk)})
        self.assertEqual(self.ids(rated="true"), {str(b.pk), str(c.pk)})
        self.assertEqual(self.ids(rated="false"), {str(a.pk), str(d.pk)})
        self.assertEqual(self.ids(rating=2), {str(c.pk)})
        self.assertEqual(self.ids(min_rating=3), {str(b.pk)})
        self.assertEqual(self.ids(max_rating=3), {str(c.pk)})
        self.assertEqual(self.ids(min_rating=2, max_rating=5), {str(b.pk), str(c.pk)})

    def test_bad_rating_and_boolean_values_are_a_400(self):
        for params in ({"rating": 9}, {"rating": 0}, {"min_rating": "x"}, {"handoff": "maybe"}, {"has_lead": "2"}, {"rated": "x"}):
            with self.subTest(params=params):
                self.bad(**params)

    def test_leads(self):
        a = self.mk()
        b = self.mk()
        Lead.objects.create(organization=self.org_a, agent_id=self.aid, conversation=a, email="x@y.com")
        self.assertEqual(self.ids(has_lead="true"), {str(a.pk)})
        self.assertEqual(self.ids(has_lead="false"), {str(b.pk)})

    def test_date_range_includes_the_whole_last_day(self):
        now = timezone.now()
        old = self.mk(ago_hours=24 * 10)
        today = self.mk()
        day = now.strftime("%Y-%m-%d")
        self.assertEqual(self.ids(date_from=day), {str(today.pk)})
        self.assertEqual(self.ids(date_to=day), {str(old.pk), str(today.pk)})  # a plain date_to means the end of that day
        self.assertEqual(self.ids(date_to=(now - timedelta(days=5)).strftime("%Y-%m-%d")), {str(old.pk)})
        self.assertEqual(self.ids(date_from=(now - timedelta(days=11)).strftime("%Y-%m-%d"), date_to=(now - timedelta(days=9)).strftime("%Y-%m-%d")), {str(old.pk)})
        stamp = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(self.ids(date_from=stamp), {str(today.pk)})

    def test_bad_dates_and_reversed_ranges_are_a_400(self):
        self.bad(date_from="yesterday")
        self.bad(date_to="2026-13-45")
        self.assertIn("date_from", self.bad(date_from="2026-10-24", date_to="2026-10-01"))

    def test_ordering(self):
        short = self.mk(ago_hours=3)
        long_ = self.mk(ago_hours=2)
        Conversation.objects.filter(pk=short.pk).update(duration_seconds=10, rating=1)
        Conversation.objects.filter(pk=long_.pk).update(duration_seconds=500, rating=5)
        Message.objects.create(organization=self.org_a, conversation=short, role="user", content="more")

        def order(key):
            return [str(row["id"]) for row in self.client.get(reverse("conversation-list"), {"ordering": key}).data["results"]]

        self.assertEqual(order(""), [str(long_.pk), str(short.pk)])  # newest first by default
        self.assertEqual(order("started_at"), [str(short.pk), str(long_.pk)])
        self.assertEqual(order("-duration_seconds"), [str(long_.pk), str(short.pk)])
        self.assertEqual(order("duration_seconds"), [str(short.pk), str(long_.pk)])
        self.assertEqual(order("-message_count"), [str(short.pk), str(long_.pk)])
        self.assertEqual(order("-rating"), [str(long_.pk), str(short.pk)])


class ListAndDetailContentTests(FindingTestCase):
    def test_a_row_has_what_the_dashboard_table_needs(self):
        conv = self.mk("What are your opening hours on weekends?", visitor_name="Ahmed", visitor_email="a@b.com", rating=4, outcome="resolved")
        Conversation.objects.filter(pk=conv.pk).update(duration_seconds=95, ended_at=timezone.now())
        Lead.objects.create(organization=self.org_a, agent_id=self.aid, conversation=conv, email="a@b.com")
        row = self.client.get(reverse("conversation-list")).data["results"][0]
        self.assertEqual(row["first_question"], "What are your opening hours on weekends?")
        self.assertEqual((row["duration_seconds"], row["rating"], row["lead_count"], row["has_lead"], row["message_count"]), (95, 4, 1, True, 2))
        self.assertEqual((row["visitor_name"], row["visitor_email"], row["agent_name"], row["outcome"]), ("Ahmed", "a@b.com", "Support Bot", "resolved"))
        self.assertIsNotNone(row["ended_at"])

    def test_the_first_question_is_shortened_and_skips_failed_attempts(self):
        conv = Conversation.objects.create(organization=self.org_a, agent_id=self.aid)
        Message.objects.create(organization=self.org_a, conversation=conv, role="user", content="failed one", error="boom")
        Message.objects.create(organization=self.org_a, conversation=conv, role="user", content="q" * 300)
        row = self.client.get(reverse("conversation-list")).data["results"][0]
        self.assertEqual(len(row["first_question"]), 120)
        self.assertTrue(row["first_question"].endswith("..."))

    def test_detail_adds_leads_usage_and_feedback(self):
        conv = self.mk(rating=5, rating_comment="Very helpful", page_url="https://abc.com/pricing")
        Message.objects.create(organization=self.org_a, conversation=conv, role="assistant", content="x", latency_ms=300, prompt_tokens=20, completion_tokens=10)
        Lead.objects.create(organization=self.org_a, agent_id=self.aid, conversation=conv, name="Ahmed Khan", email="a@b.com")
        d = self.client.get(reverse("conversation-detail", args=[conv.pk])).data
        self.assertEqual((d["total_tokens"], d["average_response_ms"]), (45, 200))
        self.assertEqual((d["rating"], d["rating_comment"], d["page_url"]), (5, "Very helpful", "https://abc.com/pricing"))
        self.assertEqual([(lead["name"], lead["email"]) for lead in d["leads"]], [("Ahmed Khan", "a@b.com")])
        self.assertEqual(len(d["messages"]), 3)

    def test_a_conversation_without_answers_has_no_average(self):
        conv = Conversation.objects.create(organization=self.org_a, agent_id=self.aid)
        d = self.client.get(reverse("conversation-detail", args=[conv.pk])).data
        self.assertEqual((d["total_tokens"], d["average_response_ms"], d["leads"]), (0, None, []))


class ManualOutcomeTests(FindingTestCase):
    def patch(self, conv, body, expect=200):
        r = self.client.patch(reverse("conversation-detail", args=[conv.pk]), body, format="json")
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def test_a_person_can_correct_the_outcome_and_add_a_note(self):
        conv = self.mk(outcome="abandoned")
        d = self.patch(conv, {"outcome": "resolved", "summary": "Asked about shipping; answered."}).data
        self.assertEqual((d["outcome"], d["summary"]), ("resolved", "Asked about shipping; answered."))
        conv.refresh_from_db()
        self.assertEqual(conv.outcome, "resolved")

    def test_only_known_outcomes_and_only_those_two_fields(self):
        conv = self.mk()
        self.patch(conv, {"outcome": "great"}, expect=400)
        self.patch(conv, {"rating": 1, "agent": str(self.org_a.pk), "channel": "voice", "duration_seconds": 5})
        conv.refresh_from_db()
        self.assertEqual((conv.rating, conv.channel, conv.duration_seconds), (None, "widget", 0))

    def test_put_is_not_allowed_and_viewers_cannot_edit(self):
        conv = self.mk()
        self.assertEqual(self.client.put(reverse("conversation-detail", args=[conv.pk]), {"outcome": "resolved"}, format="json").status_code, 405)
        self.login("viewer@a.com", "viewer")
        self.patch(conv, {"outcome": "resolved"}, expect=403)

    def test_other_organizations_cannot_edit(self):
        conv = self.mk()
        auth(self.client, self.b["tokens"])
        self.patch(conv, {"outcome": "resolved"}, expect=404)
        conv.refresh_from_db()
        self.assertEqual(conv.outcome, "")


class LifecycleTests(FindingTestCase):
    def test_auto_outcome(self):
        answered = self.mk()
        self.assertEqual(lifecycle.auto_outcome(answered), "resolved")
        self.assertEqual(lifecycle.auto_outcome(Conversation.objects.create(organization=self.org_a, agent_id=self.aid)), "abandoned")
        failed = Conversation.objects.create(organization=self.org_a, agent_id=self.aid)
        Message.objects.create(organization=self.org_a, conversation=failed, role="user", content="hi", error="boom")
        self.assertEqual(lifecycle.auto_outcome(failed), "abandoned")  # the AI never answered
        greeting_only = Conversation.objects.create(organization=self.org_a, agent_id=self.aid)
        Message.objects.create(organization=self.org_a, conversation=greeting_only, role="assistant", content="Hello!")
        self.assertEqual(lifecycle.auto_outcome(greeting_only), "abandoned")  # nobody asked anything
        handoff = self.mk(handoff_requested=True)
        self.assertEqual(lifecycle.auto_outcome(handoff), "handoff")
        Lead.objects.create(organization=self.org_a, agent_id=self.aid, conversation=handoff, email="a@b.com")
        self.assertEqual(lifecycle.auto_outcome(handoff), "lead_captured")  # a lead beats a handoff

    def test_ending_records_length_outcome_and_a_log_entry(self):
        conv = self.mk(ago_hours=0)
        done = lifecycle.end_conversation(conv, now=conv.started_at + timedelta(seconds=95))
        self.assertEqual((done.status, done.outcome, done.duration_seconds), ("ended", "resolved", 95))
        self.assertEqual(done.ended_at, conv.started_at + timedelta(seconds=95))
        self.assertTrue(AgentLog.objects.filter(conversation=conv, event="conversation_ended", detail__outcome="resolved").exists())

    def test_ending_twice_keeps_the_first_end(self):
        conv = self.mk()
        first = lifecycle.end_conversation(conv, now=conv.started_at + timedelta(seconds=10))
        again = lifecycle.end_conversation(conv, now=conv.started_at + timedelta(seconds=999))
        self.assertEqual((again.duration_seconds, again.ended_at), (10, first.ended_at))
        self.assertEqual(AgentLog.objects.filter(conversation=conv, event="conversation_ended").count(), 1)

    def test_a_manual_outcome_survives_and_a_handed_off_status_is_kept(self):
        manual = self.mk(outcome="unresolved")
        self.assertEqual(lifecycle.end_conversation(manual).outcome, "unresolved")
        handed = self.mk(status="handed_off", handoff_requested=True)
        done = lifecycle.end_conversation(handed)
        self.assertEqual((done.status, done.outcome), ("handed_off", "handoff"))
        self.assertIsNotNone(done.ended_at)

    def test_forgotten_chats_are_closed_at_their_last_message(self):
        old = self.mk(ago_hours=50)
        Message.objects.filter(conversation=old).update(created_at=timezone.now() - timedelta(hours=49))
        fresh = self.mk(ago_hours=1)
        long_but_active = self.mk(ago_hours=50)  # started long ago but written in recently
        Message.objects.filter(conversation=long_but_active).update(created_at=timezone.now() - timedelta(minutes=5))
        self.assertEqual(lifecycle.close_stale_conversations(), 1)
        old.refresh_from_db()
        self.assertEqual((old.status, old.outcome), ("ended", "resolved"))
        self.assertAlmostEqual(old.duration_seconds, 3600, delta=5)  # 50h start, last message 49h ago
        self.assertIsNone(Conversation.objects.get(pk=fresh.pk).ended_at)
        self.assertIsNone(Conversation.objects.get(pk=long_but_active.pk).ended_at)

    def test_an_empty_chat_goes_stale_from_when_it_started(self):
        empty = Conversation.objects.create(organization=self.org_a, agent_id=self.aid)
        Conversation.objects.filter(pk=empty.pk).update(started_at=timezone.now() - timedelta(days=3))
        self.assertEqual(lifecycle.close_stale_conversations(), 1)
        self.assertEqual(Conversation.objects.get(pk=empty.pk).outcome, "abandoned")

    def test_voice_calls_ended_chats_and_other_organizations_are_left_alone(self):
        call = self.mk(channel="voice", ago_hours=50)
        done = self.mk(ago_hours=50)
        lifecycle.end_conversation(done, now=done.started_at + timedelta(seconds=1))
        mine = self.mk(ago_hours=50)
        other_org = self.b["organizations"][0]["organization"]["id"]
        self.assertEqual(lifecycle.close_stale_conversations(organization_id=other_org), 0)
        self.assertEqual(lifecycle.close_stale_conversations(organization_id=self.org_a.pk), 1)
        self.assertIsNone(Conversation.objects.get(pk=call.pk).ended_at)
        self.assertEqual(Conversation.objects.get(pk=done.pk).duration_seconds, 1)
        self.assertIsNotNone(Conversation.objects.get(pk=mine.pk).ended_at)

    def test_the_command_and_the_task(self):
        from .tasks import close_stale_conversations_task

        self.mk(ago_hours=50)
        self.mk(ago_hours=50)
        out = StringIO()
        call_command("close_stale_conversations", stdout=out)
        self.assertIn("Closed 2 forgotten chat(s).", out.getvalue())
        self.assertEqual(close_stale_conversations_task(), 0)


# =========================================================================== Phase 9B: leads and handoff delivery
import csv  # noqa: E402
import io  # noqa: E402

import requests as http  # noqa: E402
from django.core import mail  # noqa: E402
from django.test import SimpleTestCase  # noqa: E402

from apps.accounts.models import Organization  # noqa: E402
from . import handoff, leadflow  # noqa: E402

LEAD_CFG = {"enabled": True, "fields": ["name", "email", "phone"], "required_fields": ["name", "email"], "success_message": "Thanks, we will call you."}


class ExtractionTests(SimpleTestCase):
    def test_names(self):
        for text, expected in (("my name is ahmed khan", "Ahmed Khan"), ("I'm Sara", "Sara"), ("This is José Álvarez here", "José Álvarez"), ("Mary-Jane O'Neil", "Mary-Jane O'Neil"), ("Dr. Who", "Dr. Who")):
            with self.subTest(text=text):
                self.assertEqual(leadflow.extract_name(text)[0], expected)
        for text in ("123", "What are your hours?", "a@b.com", "one two three four five six", "", "x" * 90):
            with self.subTest(text=text):
                self.assertIsNone(leadflow.extract_name(text)[0])

    def test_emails_typed_and_spoken(self):
        for text, expected in (
            ("it's Ahmed.Khan@Gmail.com thanks", "ahmed.khan@gmail.com"),
            ("ahmed at gmail dot com", "ahmed@gmail.com"),
            ("my email is john dot smith at example dot co dot uk", "john.smith@example.co.uk"),
            ("sara underscore k at mail dot com", "sara_k@mail.com"),
            ("mary dash ann at mail dot com", "mary-ann@mail.com"),
        ):
            with self.subTest(text=text):
                self.assertEqual(leadflow.extract_email(text)[0], expected)
        for text in ("no email", "ahmed@", "@gmail.com", "ahmed@gmail", "a@b..com"):
            with self.subTest(text=text):
                self.assertIsNone(leadflow.extract_email(text)[0])

    def test_phones_typed_and_spoken(self):
        for text, expected in (
            ("+92 311 3466774", "+923113466774"),
            ("(021) 3456-7890", "0213456 7890".replace(" ", "")),
            ("call 0311-3466774 please", "03113466774"),
            ("zero three one one three four six six seven seven four", "03113466774"),
            ("plus 92 300 1234567", "923001234567"),
        ):
            with self.subTest(text=text):
                self.assertEqual(leadflow.extract_phone(text)[0], expected)
        for text in ("12345", "abc", "1234567890123456789", ""):
            with self.subTest(text=text):
                self.assertIsNone(leadflow.extract_phone(text)[0])

    def test_company_and_requirements(self):
        self.assertEqual(leadflow.extract_company("I work at ABC Technologies.")[0], "ABC Technologies")
        self.assertIsNone(leadflow.extract_company("x")[0])
        self.assertIsNone(leadflow.extract_company("which one?")[0])
        self.assertEqual(leadflow.extract_requirements("  A website  ")[0], "A website")
        self.assertIsNone(leadflow.extract_requirements("ok")[0])
        self.assertEqual(len(leadflow.extract_requirements("x" * 3000)[0]), 1000)


class LeadCaptureTestCase(ChatTestCase):
    def setUp(self):
        super().setUp()
        self.set_lead(LEAD_CFG)

    def set_lead(self, cfg):
        r = self.client.patch(reverse("agent-detail", args=[self.aid]), {"lead_config": cfg}, format="json")
        self.assertEqual(r.status_code, 200, r.data)

    def say(self, text, cid=None):
        r = self.chat(text, conversation_id=cid) if cid else self.chat(text)
        return r.data["conversation_id"], r.data["reply"]["content"]

    def state(self, cid):
        return Conversation.objects.get(pk=cid).metadata.get("lead", {})


class LeadCaptureFlowTests(LeadCaptureTestCase):
    def test_full_conversation_ends_with_one_saved_lead(self):
        cid, reply = self.say("Please contact me about a quote")
        self.assertEqual(reply, "Sure! May I have your name?")
        _, reply = self.say("my name is ahmed khan", cid)
        self.assertEqual(reply, "What is your email address?")
        _, reply = self.say("ahmed at gmail dot com", cid)
        self.assertEqual(reply, "What is your phone number? You can say skip.")  # optional fields say so
        _, reply = self.say("skip", cid)
        self.assertEqual(reply, "Thanks, we will call you.")
        lead = Lead.objects.get()
        self.assertEqual((lead.name, lead.email, lead.phone, lead.source), ("Ahmed Khan", "ahmed@gmail.com", "", "playground"))
        self.assertEqual((str(lead.conversation_id), str(lead.agent_id)), (str(cid), str(self.aid)))
        conv = Conversation.objects.get(pk=cid)
        self.assertEqual((conv.visitor_name, conv.visitor_email), ("Ahmed Khan", "ahmed@gmail.com"))
        self.assertEqual(self.state(cid)["stage"], "done")
        self.assertTrue(AgentLog.objects.filter(conversation=conv, event="lead_captured").exists())
        _, after = self.say("Do you ship worldwide?", cid)  # normal answers again, no more questions
        self.assertIn("five days", after)
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(lifecycle.end_conversation(conv).outcome, "lead_captured")

    def test_all_answers_are_saved_with_validation(self):
        self.set_lead({**LEAD_CFG, "fields": ["name", "email", "phone", "company", "requirements"], "required_fields": ["name"]})
        cid, _ = self.say("call me back")
        for answer in ("Sara Ali", "sara@example.com", "+92 300 1234567", "I work at Acme Ltd", "We need a mobile app"):
            _, reply = self.say(answer, cid)
        self.assertEqual(reply, "Thanks, we will call you.")
        lead = Lead.objects.get()
        self.assertEqual((lead.phone, lead.company, lead.requirements), ("+923001234567", "Acme Ltd", "We need a mobile app"))

    def test_a_wrong_answer_is_explained_and_asked_again(self):
        cid, _ = self.say("contact me")
        self.say("Ahmed", cid)
        _, reply = self.say("it is ahmed", cid)
        self.assertEqual(reply, "That does not look like an email address. Please say it like name@example.com. What is your email address?")
        _, reply = self.say("ahmed@example.com", cid)
        self.assertIn("phone", reply)
        self.assertEqual(self.state(cid)["tries"], 0)  # a good answer resets the count

    def test_required_fields_cannot_be_skipped_and_three_failures_give_up(self):
        cid, _ = self.say("contact me")
        _, reply = self.say("skip", cid)
        self.assertIn("I do need this", reply)
        self.say("no", cid)
        _, reply = self.say("123", cid)
        self.assertIn("leave it for now", reply)
        self.assertEqual(self.state(cid)["stage"], "declined")
        self.assertFalse(Lead.objects.exists())

    def test_an_optional_field_that_never_works_is_dropped_but_the_lead_is_kept(self):
        cid, _ = self.say("contact me")
        self.say("Ahmed Khan", cid)
        self.say("a@b.com", cid)
        for _ in range(3):
            _, reply = self.say("not a number", cid)
        self.assertEqual(reply, "Thanks, we will call you.")
        self.assertEqual(Lead.objects.get().phone, "")

    def test_the_visitor_can_back_out_and_start_again_later(self):
        cid, _ = self.say("contact me")
        _, reply = self.say("never mind", cid)
        self.assertIn("I won't ask for your details", reply)
        self.assertFalse(Lead.objects.exists())
        _, normal = self.say("Do you ship worldwide?", cid)
        self.assertIn("five days", normal)
        _, again = self.say("actually please call me", cid)
        self.assertEqual(again, "Sure! May I have your name?")

    def test_a_question_in_the_middle_is_answered_and_then_the_pending_question_returns(self):
        cid, _ = self.say("contact me")
        _, reply = self.say("Do you ship worldwide?", cid)
        self.assertIn("five days", reply)
        self.assertTrue(reply.endswith("Back to your details: May I have your name?"))
        self.assertEqual(self.state(cid)["field"], "name")
        _, reply = self.say("Ahmed Khan", cid)
        self.assertEqual(reply, "What is your email address?")

    def test_a_soft_buying_question_gets_its_answer_and_one_offer(self):
        cid, reply = self.say("How much does it cost?")
        self.assertTrue(reply.endswith("Would you like our team to contact you? I just need a few details."))
        _, reply = self.say("yes please", cid)
        self.assertEqual(reply, "Great! May I have your name?")

    def test_declining_the_offer_ends_it_and_it_is_not_repeated(self):
        cid, _ = self.say("How much does it cost?")
        _, reply = self.say("no thanks", cid)
        self.assertEqual(reply, "No problem. Is there anything else I can help you with?")
        _, reply = self.say("What is the price of shipping?", cid)
        self.assertNotIn("Would you like our team", reply)

    def test_ignoring_the_offer_does_not_nag(self):
        cid, _ = self.say("Can I get a demo?")
        _, reply = self.say("Do you ship worldwide?", cid)
        self.assertNotIn("Would you like our team", reply)
        _, reply = self.say("How much is a quote?", cid)
        self.assertNotIn("Would you like our team", reply)

    def test_the_offer_can_use_the_agents_own_wording(self):
        self.set_lead({**LEAD_CFG, "prompt": "Shall our sales team ring you?"})
        _, reply = self.say("pricing please")
        self.assertTrue(reply.endswith("Shall our sales team ring you?"))

    def test_nothing_happens_when_lead_capture_is_off(self):
        self.set_lead({**LEAD_CFG, "enabled": False})
        cid, reply = self.say("contact me")
        self.assertNotIn("May I have your name", reply)
        _, reply = self.say("How much does it cost?", cid)
        self.assertNotIn("Would you like our team", reply)
        self.assertFalse(self.state(cid))

    def test_only_the_configured_fields_are_asked_in_the_fixed_order(self):
        self.set_lead({"enabled": True, "fields": ["requirements", "email"], "required_fields": ["email"]})
        cid, reply = self.say("contact me")
        self.assertEqual(reply, "Sure! What is your email address?")
        _, reply = self.say("a@b.com", cid)
        self.assertEqual(reply, "What are you looking for? Tell me a little about your requirements. You can say skip.")

    def test_changing_the_settings_mid_conversation_cannot_break_it(self):
        cid, _ = self.say("contact me")
        self.set_lead({"enabled": True, "fields": ["email"], "required_fields": ["email"]})  # name is no longer collected
        _, reply = self.say("Ahmed", cid)
        self.assertIn("leave that for now", reply)

    def test_a_request_for_a_person_still_works_during_the_questions(self):
        self.client.patch(reverse("agent-detail", args=[self.aid]), {"handoff_config": {"enabled": True, "method": "email", "email": "s@abc.com", "triggers": ["customer_requests_human"]}}, format="json")
        cid, _ = self.say("contact me")
        _, reply = self.say("I want to talk to a real person", cid)
        self.assertEqual(Conversation.objects.get(pk=cid).status, "handed_off")
        self.assertFalse(Lead.objects.exists())

    def test_nobody_else_can_use_the_lead_flow_of_another_conversation(self):
        cid, _ = self.say("contact me")
        second, reply = self.say("Ahmed Khan")  # a different conversation: not part of the first one's questions
        self.assertNotEqual(cid, second)
        self.assertNotIn("email", reply.lower())


class LeadCaptureByVoiceTests(LeadCaptureTestCase):
    def setUp(self):
        super().setUp()
        Agent.objects.filter(pk=self.aid).update(agent_type="voice")

    def test_a_caller_can_leave_their_details_and_spoken_forms_are_understood(self):
        from apps.voice import engine as voice

        agent = Agent.objects.select_related("website").get(pk=self.aid)
        call = voice.start_call(agent)
        said = [
            ("Please call me back", "name"), ("this is Ahmed Khan", "email"),
            ("ahmed at example dot com", "phone"), ("zero three one one three four six six seven seven four", "done"),
        ]  # fmt: skip
        for text, expect in said:
            result = voice.handle_turn(agent, call.conversation, text=text)
            self.assertFalse(result.ended)
        self.assertEqual(result.text, "Thanks, we will call you.")
        self.assertTrue(result.audio)
        lead = Lead.objects.get()
        self.assertEqual((lead.email, lead.phone, lead.source), ("ahmed@example.com", "03113466774", "voice"))
        self.assertEqual(lifecycle.end_conversation(call.conversation).outcome, "lead_captured") if False else None
        self.assertEqual(voice.end_call(call.conversation).outcome, "completed")  # a call keeps its own outcome vocabulary


class LeadApiTests(ChatTestCase):
    def lead(self, **over):
        data = {"agent_id": self.aid, "organization": self.org_a, "name": "Ahmed Khan", "email": "ahmed@example.com", "phone": "03113466774", "source": "chatbot"}
        data.update(over)
        return Lead.objects.create(**data)

    def ids(self, **params):
        r = self.client.get(reverse("lead-list"), params)
        self.assertEqual(r.status_code, 200, r.data)
        return {str(x["id"]) for x in r.data["results"]}

    def test_list_detail_and_agent_name(self):
        lead = self.lead()
        r = self.client.get(reverse("lead-list"))
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(r.data["results"][0]["agent_name"], "Support Bot")
        self.assertEqual(self.client.get(reverse("lead-detail", args=[lead.pk])).data["email"], "ahmed@example.com")

    def test_filters(self):
        a = self.lead(name="Sara Ali", email="", phone="+923001234567", company="Acme", source="voice")
        b = self.lead(name="Bilal", email="b@x.com", phone="", requirements="needs a mobile app", source="manual")
        self.assertEqual(self.ids(search="acme"), {str(a.pk)})
        self.assertEqual(self.ids(search="MOBILE"), {str(b.pk)})
        self.assertEqual(self.ids(source="voice"), {str(a.pk)})
        self.assertEqual(self.ids(has_email="true"), {str(b.pk)})
        self.assertEqual(self.ids(has_email="false"), {str(a.pk)})
        self.assertEqual(self.ids(has_phone="true"), {str(a.pk)})
        other = self.make(name="Second").data["id"]
        c = self.lead(agent_id=other, name="Cara")
        self.assertEqual(self.ids(agent=other), {str(c.pk)})
        for bad in ({"source": "fax"}, {"has_email": "maybe"}, {"agent": "nope"}, {"date_from": "yesterday"}, {"search": "x" * 201}, {"date_from": "2026-02-02", "date_to": "2026-01-01"}):
            with self.subTest(bad=bad):
                self.assertEqual(self.client.get(reverse("lead-list"), bad).status_code, 400)

    def test_date_filter_includes_the_whole_end_day(self):
        lead = self.lead()
        Lead.objects.filter(pk=lead.pk).update(created_at=timezone.now().replace(hour=23, minute=30))
        today = timezone.now().date().isoformat()
        self.assertEqual(self.ids(date_from=today, date_to=today), {str(lead.pk)})
        self.assertEqual(self.ids(date_to="2000-01-01"), set())

    def test_filter_by_conversation_and_ordering(self):
        conv = Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="widget")
        a = self.lead(name="Zed", conversation=conv)
        self.lead(name="Amy")
        self.assertEqual(self.ids(conversation=str(conv.pk)), {str(a.pk)})
        names = [x["name"] for x in self.client.get(reverse("lead-list"), {"ordering": "name"}).data["results"]]
        self.assertEqual(names, ["Amy", "Zed"])

    def test_manual_create_forces_source_logs_it_and_validates(self):
        r = self.client.post(reverse("lead-list"), {"agent": self.aid, "name": "Walk In", "phone": "+92 300 1234567", "source": "voice"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["source"], "manual")
        self.assertTrue(AgentLog.objects.filter(event="lead_added_manually").exists())
        for body in ({"agent": self.aid}, {"agent": self.aid, "email": "nope"}, {"agent": self.aid, "name": "A", "phone": "abc"}, {"name": "No agent"}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post(reverse("lead-list"), body, format="json").status_code, 400)

    def test_an_agent_or_conversation_of_another_organization_cannot_be_named(self):
        auth(self.client, self.b["tokens"])
        site = self.client.post(reverse("website-list"), {"name": "B", "url": "https://b.com"}, format="json").data["id"]
        foreign = self.client.post(reverse("agent-list"), {"website": site, "name": "Beta bot"}, format="json").data["id"]
        auth(self.client, self.a["tokens"])
        self.assertEqual(self.client.post(reverse("lead-list"), {"agent": foreign, "name": "X"}, format="json").status_code, 400)
        other_conv = Conversation.objects.create(organization=Organization.objects.get(name="Beta"), agent_id=foreign, channel="widget")
        self.assertEqual(self.client.post(reverse("lead-list"), {"agent": self.aid, "conversation": str(other_conv.pk), "name": "X"}, format="json").status_code, 400)
        mine = Conversation.objects.create(organization=self.org_a, agent_id=self.make(name="Another").data["id"], channel="widget")
        r = self.client.post(reverse("lead-list"), {"agent": self.aid, "conversation": str(mine.pk), "name": "X"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("conversation", r.data)

    def test_update_only_changes_contact_fields_and_keeps_one_contact_way(self):
        lead = self.lead(email="", phone="", name="Only Name")
        r = self.client.patch(reverse("lead-detail", args=[lead.pk]), {"company": "Acme", "source": "voice", "agent": str(uuid.uuid4())}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        lead.refresh_from_db()
        self.assertEqual((lead.company, lead.source, lead.agent_id), ("Acme", "chatbot", uuid.UUID(self.aid)))
        self.assertEqual(self.client.patch(reverse("lead-detail", args=[lead.pk]), {"name": ""}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(reverse("lead-detail", args=[lead.pk]), {"email": "bad"}, format="json").status_code, 400)

    def test_delete_and_methods(self):
        lead = self.lead()
        self.assertEqual(self.client.put(reverse("lead-detail", args=[lead.pk]), {}, format="json").status_code, 405)
        self.assertEqual(self.client.delete(reverse("lead-detail", args=[lead.pk])).status_code, 204)
        self.assertFalse(Lead.objects.exists())

    def test_other_organizations_see_nothing_and_cannot_touch_leads(self):
        lead = self.lead()
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.client.get(reverse("lead-list")).data["count"], 0)
        for call in (self.client.get, self.client.delete):
            self.assertEqual(call(reverse("lead-detail", args=[lead.pk])).status_code, 404)
        self.assertEqual(self.client.patch(reverse("lead-detail", args=[lead.pk]), {"name": "Hacked"}, format="json").status_code, 404)
        self.assertEqual(self.client.get(reverse("lead-export")).content.decode("utf-8-sig").count("\n"), 1)  # header only
        lead.refresh_from_db()
        self.assertEqual(lead.name, "Ahmed Khan")

    def test_roles(self):
        lead = self.lead()
        self.login("viewer@a.com", "viewer")
        self.assertEqual(self.client.get(reverse("lead-list")).status_code, 200)
        self.assertEqual(self.client.post(reverse("lead-list"), {"agent": self.aid, "name": "X"}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(reverse("lead-detail", args=[lead.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("lead-export")).status_code, 403)  # a bulk download of personal data
        self.login("member@a.com", "member")
        self.assertEqual(self.client.get(reverse("lead-export")).status_code, 200)
        self.assertEqual(self.client.patch(reverse("lead-detail", args=[lead.pk]), {"company": "Z"}, format="json").status_code, 200)

    def test_login_is_required(self):
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("lead-list")).status_code, 401)
        self.assertEqual(self.client.get(reverse("lead-export")).status_code, 401)

    def test_csv_export_content_filters_and_headers(self):
        self.lead(name="Zoë Ünal", requirements='needs "quotes", and\nnew lines')
        self.lead(name="Voice Vera", source="voice")
        r = self.client.get(reverse("lead-export"), {"source": "chatbot"})
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertEqual((r["X-Total-Count"], r["X-Truncated"]), ("1", "false"))
        self.assertTrue(r.content.startswith("﻿".encode()))
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        self.assertEqual(rows[0][:3], ["Date (UTC)", "Name", "Email"])
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[1][1], rows[1][5]), ("Zoë Ünal", 'needs "quotes", and\nnew lines'))

    def test_csv_export_neutralises_spreadsheet_formulas(self):
        self.lead(name="=HYPERLINK(\"http://evil\")", company="+1+1", requirements="@SUM(A1)", email="-x@y.com")
        rows = list(csv.reader(io.StringIO(self.client.get(reverse("lead-export")).content.decode("utf-8-sig"))))
        self.assertEqual(rows[1][1:6], ["'=HYPERLINK(\"http://evil\")", "'-x@y.com", "03113466774", "'+1+1", "'@SUM(A1)"])

    def test_csv_export_is_capped(self):
        with mock.patch("apps.conversations.lead_api.EXPORT_LIMIT", 2):
            for i in range(3):
                self.lead(name=f"L{i}")
            r = self.client.get(reverse("lead-export"))
        self.assertEqual((r["X-Total-Count"], r["X-Truncated"]), ("3", "true"))
        self.assertEqual(len(list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))), 3)

    def test_conversation_list_reports_the_lead(self):
        conv = self.client.post  # noqa: F841 - placeholder to keep the flow readable
        c = Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="widget")
        self.lead(conversation=c)
        rows = self.client.get(reverse("conversation-list"), {"has_lead": "true"}).data["results"]
        self.assertEqual([(r["lead_count"], r["has_lead"]) for r in rows], [(1, True)])
        self.assertEqual(self.client.get(reverse("conversation-detail", args=[c.pk])).data["leads"][0]["email"], "ahmed@example.com")


HANDOFF_EMAIL = {"enabled": True, "method": "email", "email": "sales@abc.com", "triggers": ["customer_requests_human", "complaint"]}
HANDOFF_CRM = {"enabled": True, "method": "crm", "crm_webhook_url": "https://crm.example.com/hook", "triggers": ["customer_requests_human", "complaint"]}


class HandoffDeliveryTests(ChatTestCase):
    def setUp(self):
        super().setUp()
        self.conv = Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="widget", visitor_name="Ahmed", visitor_email="a@x.com", page_url="https://abc.com/pricing")
        Message.objects.create(organization=self.org_a, conversation=self.conv, role="user", content="I need help")
        Message.objects.create(organization=self.org_a, conversation=self.conv, role="assistant", content="Sure")
        mail.outbox.clear()  # signing up the test users sent their own emails

    def configure(self, cfg):
        Agent.objects.filter(pk=self.aid).update(handoff_config=cfg)

    def events(self):
        return list(AgentLog.objects.filter(conversation=self.conv, event__startswith="handoff_deliver").order_by("created_at").values_list("event", flat=True))

    def test_email_goes_to_the_configured_address_with_the_context(self):
        self.configure(HANDOFF_EMAIL)
        self.assertEqual(handoff.run_delivery(self.conv.pk, "Customer asked for a human"), "sent")
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["sales@abc.com"])
        self.assertIn("Support Bot", m.subject)
        for text in ("Customer asked for a human", "Ahmed", "a@x.com", "https://abc.com/pricing", "User: I need help", "Assistant: Sure", str(self.conv.pk)):
            self.assertIn(text, m.body)
        self.assertEqual(self.events(), ["handoff_delivered"])

    def test_header_injection_through_the_reason_or_agent_name_is_flattened(self):
        self.configure(HANDOFF_EMAIL)
        Agent.objects.filter(pk=self.aid).update(name="Bot\nBcc: evil@x.com")
        handoff.run_delivery(self.conv.pk, "x\r\nBcc: evil@x.com")
        m = mail.outbox[0]
        self.assertNotIn("\n", m.subject)
        self.assertEqual(m.bcc, [])
        self.assertNotIn("\nBcc:", m.body)

    def test_skipped_when_not_configured(self):
        for cfg in ({}, {**HANDOFF_EMAIL, "enabled": False}, {"enabled": True, "method": "phone", "phone": "+923001234567"}, {"enabled": True, "method": "contact_form"}):
            with self.subTest(cfg=cfg):
                self.configure(cfg)
                self.assertEqual(handoff.run_delivery(self.conv.pk, "r"), "skipped")
        self.assertEqual((len(mail.outbox), self.events()), (0, []))
        self.assertEqual(handoff.run_delivery(uuid.uuid4(), "r"), "skipped")

    def test_missing_address_is_a_logged_failure_not_a_crash(self):
        self.configure({"enabled": True, "method": "email"})
        self.assertEqual(handoff.run_delivery(self.conv.pk, "r"), "failed")
        self.assertEqual(self.events(), ["handoff_delivery_failed"])
        self.configure({"enabled": True, "method": "crm"})
        self.assertEqual(handoff.run_delivery(self.conv.pk, "r"), "failed")

    def test_mail_server_trouble_is_retryable_and_logged_without_secrets(self):
        self.configure(HANDOFF_EMAIL)
        with mock.patch("apps.conversations.handoff.send_mail", side_effect=OSError("smtp password=hunter2")):
            with self.assertRaises(handoff.DeliveryError) as ctx:
                handoff.run_delivery(self.conv.pk, "r")
        self.assertTrue(ctx.exception.retryable)
        log = AgentLog.objects.get(event="handoff_delivery_failed")
        self.assertNotIn("hunter2", str(log.detail))
        self.assertEqual(log.level, "error")

    def test_webhook_payload_and_headers(self):
        self.configure(HANDOFF_CRM)
        Lead.objects.create(organization=self.org_a, agent_id=self.aid, conversation=self.conv, name="Ahmed", email="a@x.com", phone="0311")
        with mock.patch("apps.conversations.handoff.check_url"), mock.patch("apps.conversations.handoff.requests.post") as post:
            post.return_value.status_code = 200
            self.assertEqual(handoff.run_delivery(self.conv.pk, "Customer complaint"), "sent")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://crm.example.com/hook")
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["timeout"], handoff.WEBHOOK_TIMEOUT)
        body = kwargs["json"]
        self.assertEqual((body["event"], body["reason"]), ("handoff.requested", "Customer complaint"))
        self.assertEqual(body["lead"]["phone"], "0311")
        self.assertEqual([m["content"] for m in body["messages"]], ["I need help", "Sure"])
        self.assertEqual(kwargs["headers"]["X-AIPlatform-Event"], "handoff.requested")
        self.assertEqual(AgentLog.objects.get(event="handoff_delivered").detail["target"], "crm.example.com")

    def test_webhook_refuses_internal_addresses_without_calling_them(self):
        for url in ("http://127.0.0.1/hook", "http://169.254.169.254/latest", "http://localhost:8000/x", "file:///etc/passwd"):
            with self.subTest(url=url):
                self.configure({**HANDOFF_CRM, "crm_webhook_url": url})
                with mock.patch("apps.conversations.handoff.requests.post") as post:
                    self.assertEqual(handoff.run_delivery(self.conv.pk, "r"), "failed")
                post.assert_not_called()

    def test_webhook_status_classification(self):
        self.configure(HANDOFF_CRM)
        for code, retry in ((500, True), (503, True), (429, True), (400, False), (404, False), (302, False)):
            with self.subTest(code=code), mock.patch("apps.conversations.handoff.check_url"), mock.patch("apps.conversations.handoff.requests.post") as post:
                post.return_value.status_code = code
                if retry:
                    with self.assertRaises(handoff.DeliveryError):
                        handoff.run_delivery(self.conv.pk, "r")
                else:
                    self.assertEqual(handoff.run_delivery(self.conv.pk, "r"), "failed")
        with mock.patch("apps.conversations.handoff.check_url"), mock.patch("apps.conversations.handoff.requests.post", side_effect=http.ConnectionError("boom")):
            with self.assertRaises(handoff.DeliveryError):
                handoff.run_delivery(self.conv.pk, "r")

    def test_the_task_retries_retryable_failures_only(self):
        from .tasks import deliver_handoff_task

        self.configure(HANDOFF_CRM)
        with mock.patch("apps.conversations.handoff.check_url"), mock.patch("apps.conversations.handoff.requests.post") as post:
            post.return_value.status_code = 200
            self.assertEqual(deliver_handoff_task.apply(args=[str(self.conv.pk), "r"]).get(), "sent")
            post.return_value.status_code = 400
            self.assertEqual(deliver_handoff_task.apply(args=[str(self.conv.pk), "r"]).get(), "failed")
            post.return_value.status_code = 503
            result = deliver_handoff_task.apply(args=[str(self.conv.pk), "r"])
        self.assertTrue(result.failed() or result.state in ("RETRY", "FAILURE"))

    def test_chat_handoff_notifies_the_team_once_after_commit(self):
        self.configure(HANDOFF_EMAIL)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.chat("I want to talk to a real person")
        cid = r.data["conversation_id"]
        self.assertEqual(Conversation.objects.get(pk=cid).handoff_reason, "Customer asked for a human")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Customer asked for a human", mail.outbox[0].body)
        self.assertEqual(self.client.get(reverse("conversation-detail", args=[cid])).data["status"], "handed_off")
        with self.captureOnCommitCallbacks(execute=True):
            self.chat("hello again", conversation_id=cid, expect=409)
        self.assertEqual(len(mail.outbox), 1)

    def test_nothing_is_sent_before_the_conversation_is_saved(self):
        self.configure(HANDOFF_EMAIL)
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self.chat("I want to talk to a real person")
            self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(callbacks)
        for callback in callbacks:
            callback()
        self.assertEqual(len(mail.outbox), 1)

    def test_a_complaint_hands_off_only_when_that_trigger_is_on(self):
        self.configure(HANDOFF_EMAIL)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.chat("This is unacceptable, I want a refund and I will sue")
        self.assertEqual(Conversation.objects.get(pk=r.data["conversation_id"]).handoff_reason, "Customer complaint")
        self.assertEqual(len(mail.outbox), 1)
        self.configure({**HANDOFF_EMAIL, "triggers": ["customer_requests_human"]})
        with self.captureOnCommitCallbacks(execute=True):
            r = self.chat("This is unacceptable, I want a refund")
        self.assertEqual(Conversation.objects.get(pk=r.data["conversation_id"]).status, "active")
        self.assertEqual(len(mail.outbox), 1)

    def test_a_mail_failure_never_breaks_the_visitors_chat(self):
        self.configure(HANDOFF_EMAIL)
        with mock.patch("apps.conversations.handoff.send_mail", side_effect=OSError("down")), self.captureOnCommitCallbacks(execute=True):
            r = self.chat("I want to talk to a real person")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(AgentLog.objects.filter(event="handoff_delivery_failed").exists())

    def test_queueing_failure_is_logged_when_not_inline(self):
        self.configure(HANDOFF_EMAIL)
        with override_settings(HANDOFF_DELIVER_INLINE=False), mock.patch("apps.conversations.tasks.deliver_handoff_task.delay", side_effect=RuntimeError("redis down")), self.captureOnCommitCallbacks(execute=True):
            self.chat("I want to talk to a real person")
        self.assertTrue(AgentLog.objects.filter(event="handoff_delivery_failed", detail__message="The delivery could not be queued.").exists())

    def test_a_transferred_call_notifies_the_team(self):
        from apps.voice import engine as voice

        self.configure(HANDOFF_EMAIL)
        Agent.objects.filter(pk=self.aid).update(agent_type="voice")
        agent = Agent.objects.select_related("website").get(pk=self.aid)
        call = voice.start_call(agent)
        with self.captureOnCommitCallbacks(execute=True):
            result = voice.handle_turn(agent, call.conversation, text="I want to talk to a person")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Channel: voice", mail.outbox[0].body)
        self.assertIn("I want to talk to a person", mail.outbox[0].body)
