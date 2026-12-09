from unittest import mock

from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.tests import auth
from apps.agents.models import Agent
from apps.agents.tests import AgentAPITestCase
from apps.conversations.models import AgentLog, Conversation
from apps.providers.base import LLMResult, ProviderError

ORIGIN = "https://abc.com"
VISITOR = "v" * 24


class WidgetTestCase(AgentAPITestCase):
    def setUp(self):
        super().setUp()
        self.aid = self.ready_agent()
        self.client.post(reverse("agent-publish", args=[self.aid]))
        self.agent = Agent.objects.get(pk=self.aid)
        self.key = self.agent.public_key
        self.visitor = APIClient()  # a stranger on the internet: no login

    def cfg(self, origin=ORIGIN, key=None):
        return self.visitor.get(reverse("public-config", args=[key or self.key]), HTTP_ORIGIN=origin) if origin is not None else self.visitor.get(reverse("public-config", args=[key or self.key]))

    def say(self, message="Do you ship worldwide?", expect=200, key=None, origin=ORIGIN, visitor_id=VISITOR, **extra):
        body = {"message": message, "visitor_id": visitor_id, **extra}
        headers = {"HTTP_ORIGIN": origin} if origin else {}
        r = self.visitor.post(reverse("public-chat", args=[key or self.key]), body, format="json", **headers)
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def set_status(self, status):
        Agent.objects.filter(pk=self.aid).update(status=status)


class PublicConfigTests(WidgetTestCase):
    def test_visitors_get_only_what_the_widget_needs(self):
        d = self.cfg().data
        self.assertEqual(set(d), {"name", "welcome_message", "language", "widget", "lead"})
        self.assertEqual(d["lead"], {"enabled": False})
        self.assertEqual(d["name"], "Support Bot")
        self.assertIn("ABC Technologies", d["welcome_message"])
        self.assertEqual(d["widget"]["theme"]["primary_color"], "#2563EB")
        self.assertNotIn("name", d["widget"])
        text = str(d)
        for secret in ("system_instructions", "handoff", "crm", "business_information", self.aid):
            self.assertNotIn(secret, text)

    def test_widget_name_overrides_agent_name(self):
        self.client.patch(reverse("agent-detail", args=[self.aid]), {"widget_config": {"name": "Ayesha"}}, format="json")
        self.assertEqual(self.cfg().data["name"], "Ayesha")

    def test_only_published_chat_agents_are_visible(self):
        for status in ("draft", "testing", "paused", "archived"):
            with self.subTest(status=status):
                self.set_status(status)
                self.assertEqual(self.cfg().status_code, 404)
        self.set_status("published")
        self.assertEqual(self.cfg().status_code, 200)
        Agent.objects.filter(pk=self.aid).update(agent_type="voice")
        self.assertEqual(self.cfg().status_code, 404)
        Agent.objects.filter(pk=self.aid).update(agent_type="conversational")
        self.assertEqual(self.cfg().status_code, 200)

    def test_unknown_key_and_inactive_organization(self):
        self.assertEqual(self.cfg(key="agt_nope").status_code, 404)
        self.org_a.is_active = False
        self.org_a.save()
        self.assertEqual(self.cfg().status_code, 404)

    def test_the_agent_id_is_not_a_public_key(self):
        self.assertEqual(self.cfg(key=self.aid).status_code, 404)


class OriginAndCorsTests(WidgetTestCase):
    def setUp(self):
        super().setUp()  # the website allows abc.com (see SITE)

    def test_allowed_domain_and_its_subdomains(self):
        for origin in ("https://abc.com", "https://www.abc.com", "http://shop.eu.abc.com:8443"):
            with self.subTest(origin=origin):
                self.assertEqual(self.cfg(origin).status_code, 200)

    def test_other_sites_are_refused_including_lookalikes(self):
        for origin in ("https://evil.com", "https://evil-abc.com", "https://abc.com.evil.com", "null", "https://abc.co"):
            with self.subTest(origin=origin):
                self.assertEqual(self.cfg(origin).status_code, 403)
                self.say(origin=origin, expect=403)
        self.assertEqual(Conversation.objects.count(), 0)

    def test_no_origin_header_is_not_a_browser_page_and_is_allowed(self):
        self.assertEqual(self.cfg(origin=None).status_code, 200)

    def test_empty_allow_list_means_any_site(self):
        self.agent.website.allowed_domains = []
        self.agent.website.save()
        self.assertEqual(self.cfg("https://anything.example").status_code, 200)

    def test_cors_headers_follow_the_same_rule(self):
        url = reverse("public-chat", args=[self.key])
        ask = {"HTTP_ACCESS_CONTROL_REQUEST_METHOD": "POST", "HTTP_ACCESS_CONTROL_REQUEST_HEADERS": "content-type"}
        ok = self.visitor.options(url, HTTP_ORIGIN="https://www.abc.com", **ask)
        self.assertEqual(ok["Access-Control-Allow-Origin"], "https://www.abc.com")
        bad = self.visitor.options(url, HTTP_ORIGIN="https://evil.com", **ask)
        self.assertNotIn("Access-Control-Allow-Origin", bad)
        self.assertEqual(self.cfg("https://abc.com")["Access-Control-Allow-Origin"], "https://abc.com")
        self.assertNotIn("Access-Control-Allow-Origin", self.cfg("https://evil.com"))

    def test_cors_is_not_opened_for_the_rest_of_the_api(self):
        r = self.visitor.options(reverse("agent-list"), HTTP_ORIGIN="https://abc.com", HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
        self.assertNotIn("Access-Control-Allow-Origin", r)
        r = self.visitor.get(reverse("agent-list"), HTTP_ORIGIN="https://abc.com")
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("Access-Control-Allow-Origin", r)


class PublicChatTests(WidgetTestCase):
    def test_visitor_chats_without_an_account(self):
        d = self.say(page_url="https://abc.com/pricing").data
        self.assertIn("five days", d["reply"]["content"])
        self.assertEqual(set(d["reply"]), {"id", "role", "content", "created_at"})  # no tokens, model, sources
        self.assertFalse(d["handoff"])
        conv = Conversation.objects.get(pk=d["conversation_id"])
        self.assertEqual((conv.channel, conv.visitor_id, conv.page_url), ("widget", VISITOR, "https://abc.com/pricing"))
        self.assertEqual(conv.agent_id, self.agent.pk)
        self.assertEqual(conv.organization_id, self.agent.organization_id)
        # it shows up for the owner in the dashboard
        lst = self.client.get(reverse("conversation-list") + "?channel=widget")
        self.assertEqual(lst.data["count"], 1)

    def test_bad_page_url_is_dropped(self):
        d = self.say(page_url="javascript:alert(1)").data
        self.assertEqual(Conversation.objects.get(pk=d["conversation_id"]).page_url, "")

    def test_conversation_continues_and_history_is_visible_to_the_same_visitor(self):
        first = self.say().data["conversation_id"]
        self.say("And returns?", conversation_id=first)
        self.assertEqual(Conversation.objects.count(), 1)
        r = self.visitor.get(reverse("public-history", args=[self.key, first]), {"visitor_id": VISITOR}, HTTP_ORIGIN=ORIGIN)
        self.assertEqual(r.status_code, 200)
        self.assertEqual([m["role"] for m in r.data["messages"]], ["user", "assistant", "user", "assistant"])
        self.assertEqual(set(r.data["messages"][0]), {"id", "role", "content", "created_at"})

    def test_other_visitors_cannot_read_or_continue_a_conversation(self):
        first = self.say().data["conversation_id"]
        other = "o" * 24
        self.say(conversation_id=first, visitor_id=other, expect=404)
        r = self.visitor.get(reverse("public-history", args=[self.key, first]), {"visitor_id": other}, HTTP_ORIGIN=ORIGIN)
        self.assertEqual(r.status_code, 404)
        r = self.visitor.get(reverse("public-history", args=[self.key, first]), HTTP_ORIGIN=ORIGIN)
        self.assertEqual(r.status_code, 400)  # the visitor id is required

    def test_playground_conversations_are_not_reachable_from_the_public_api(self):
        pid = self.client.post(reverse("agent-chat", args=[self.aid]), {"message": "hi"}, format="json").data["conversation_id"]
        owner_visitor_id = Conversation.objects.get(pk=pid).visitor_id  # a valid-looking id, even the right one
        self.say(conversation_id=pid, visitor_id=owner_visitor_id, expect=404)
        r = self.visitor.get(reverse("public-history", args=[self.key, pid]), {"visitor_id": owner_visitor_id}, HTTP_ORIGIN=ORIGIN)
        self.assertEqual(r.status_code, 404)

    def test_conversation_of_another_agent_cannot_be_continued(self):
        first = self.say().data["conversation_id"]
        other = self.ready_agent(name="Second")
        self.client.post(reverse("agent-publish", args=[other]))
        other_key = Agent.objects.get(pk=other).public_key
        self.say(key=other_key, conversation_id=first, expect=404)

    def test_validation(self):
        bad = ({"message": "hi"}, {"message": "hi", "visitor_id": "short"}, {"message": "hi", "visitor_id": "bad id with spaces!!!"},
               {"message": "  ", "visitor_id": VISITOR}, {"message": "x" * 2001, "visitor_id": VISITOR},
               {"message": "hi", "visitor_id": VISITOR, "conversation_id": "nope"})  # fmt: skip
        for body in bad:
            with self.subTest(body=str(body)[:40]):
                r = self.visitor.post(reverse("public-chat", args=[self.key]), body, format="json", HTTP_ORIGIN=ORIGIN)
                self.assertEqual(r.status_code, 400)
        self.assertEqual(Conversation.objects.count(), 0)

    def test_handoff_gives_contact_options_but_never_the_crm_address(self):
        self.client.patch(
            reverse("agent-detail", args=[self.aid]),
            {"handoff_config": {"enabled": True, "method": "email", "email": "help@abc.com", "phone": "+92 21 111 222", "crm_webhook_url": "https://crm.example.com/hook"}},
            format="json",
        )
        d = self.say("I want to speak to a real person").data
        self.assertTrue(d["handoff"])
        self.assertEqual(d["handoff_contact"], {"method": "email", "email": "help@abc.com", "phone": "+92 21 111 222"})
        self.assertNotIn("crm", str(d))
        again = self.say("hello?", conversation_id=d["conversation_id"], expect=409)
        self.assertIn("passed to our team", again.data["detail"])

    def test_ai_failure_is_a_safe_503_and_retry_works(self):
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.side_effect = ProviderError("The AI model could not answer right now.", detail="sk-secret")
            r = self.say(expect=503)
        self.assertNotIn("sk-secret", str(r.data))
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.return_value = LLMResult(text="ok", model="m")
            self.say(conversation_id=r.data["conversation_id"])

    def test_published_state_is_checked_on_every_message(self):
        first = self.say().data["conversation_id"]
        self.set_status("paused")
        self.say(conversation_id=first, expect=404)


class AbuseLimitTests(WidgetTestCase):
    def test_per_ip_rate_limit(self):
        with mock.patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"widget": "2/min"}):
            self.say()
            self.say()
            self.say(expect=429)

    def test_per_agent_hourly_budget_applies_to_all_visitors(self):
        with override_settings(WIDGET_AGENT_HOURLY_LIMIT=2):
            self.say(visitor_id="a" * 20)
            self.say(visitor_id="b" * 20)
            r = self.say(visitor_id="c" * 20, expect=429)
        self.assertIn("busy", str(r.data["detail"]))

    def test_budget_is_per_agent(self):
        other = self.ready_agent(name="Second")
        self.client.post(reverse("agent-publish", args=[other]))
        key2 = Agent.objects.get(pk=other).public_key
        with override_settings(WIDGET_AGENT_HOURLY_LIMIT=1):
            self.say()
            self.say(expect=429)
            self.say(key=key2)


class WidgetScriptTests(WidgetTestCase):
    def test_script_is_served_publicly_and_cached(self):
        r = self.visitor.get("/widget.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r["Content-Type"])
        self.assertIn("max-age", r["Cache-Control"])
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        body = r.content.decode()
        self.assertIn("data-agent", body)

    def test_script_never_puts_visitor_or_ai_text_into_html(self):
        body = self.visitor.get("/widget.js").content.decode()
        # innerHTML is only used for the two fixed icons
        self.assertEqual(body.count(".innerHTML"), 1)
        self.assertNotIn("insertAdjacentHTML", body)
        self.assertNotIn("document.write", body)
        self.assertNotIn("eval(", body)


class EmbedOwnerTests(WidgetTestCase):
    def url(self, name):
        return reverse(f"agent-{name}", args=[self.aid])

    def test_embed_snippet(self):
        d = self.client.get(self.url("embed")).data
        self.assertEqual(d["public_key"], self.key)
        self.assertTrue(d["live"])
        self.assertTrue(d["script_url"].endswith("/widget.js"))
        self.assertEqual(d["snippet"], f'<script src="{d["script_url"]}" data-agent="{self.key}" async></script>')
        with override_settings(PUBLIC_BASE_URL="https://api.example.com/"):
            self.assertEqual(self.client.get(self.url("embed")).data["script_url"], "https://api.example.com/widget.js")

    def test_embed_notes(self):
        self.set_status("paused")
        d = self.client.get(self.url("embed")).data
        self.assertFalse(d["live"])
        self.assertTrue(any("published" in n for n in d["notes"]))
        self.agent.website.allowed_domains = []
        self.agent.website.save()
        self.assertTrue(any("allowed domains" in n for n in self.client.get(self.url("embed")).data["notes"]))

    def test_public_key_is_exposed_but_read_only_and_unique(self):
        d = self.client.get(self.url("detail")).data
        self.assertEqual(d["public_key"], self.key)
        self.client.patch(self.url("detail"), {"public_key": "agt_hacked"}, format="json")
        self.assertEqual(Agent.objects.get(pk=self.aid).public_key, self.key)
        keys = {self.make(name=f"n{i}").data["public_key"] for i in range(3)}
        self.assertEqual(len(keys), 3)
        self.assertTrue(all(k.startswith("agt_") and len(k) > 20 for k in keys))

    def test_duplicate_gets_its_own_key(self):
        copy = self.client.post(self.url("duplicate"), {}, format="json").data
        self.assertNotEqual(copy["public_key"], self.key)

    def test_rotating_the_key_disables_the_old_snippet(self):
        r = self.client.post(reverse("agent-rotate-key", args=[self.aid]))
        self.assertEqual(r.status_code, 200)
        new = r.data["public_key"]
        self.assertNotEqual(new, self.key)
        self.assertEqual(self.cfg(key=self.key).status_code, 404)
        self.assertEqual(self.cfg(key=new).status_code, 200)
        self.assertTrue(AgentLog.objects.filter(agent_id=self.aid, event="public_key_rotated").exists())

    def test_roles_and_isolation(self):
        self.login("viewer@a.com", "viewer")
        self.assertEqual(self.client.get(self.url("embed")).status_code, 200)
        self.assertEqual(self.client.post(reverse("agent-rotate-key", args=[self.aid])).status_code, 403)
        self.login("member@a.com", "member")
        self.assertEqual(self.client.post(reverse("agent-rotate-key", args=[self.aid])).status_code, 403)
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.client.get(self.url("embed")).status_code, 404)
        self.assertEqual(self.client.post(reverse("agent-rotate-key", args=[self.aid])).status_code, 404)
        self.assertEqual(Agent.objects.get(pk=self.aid).public_key, self.key)


# =========================================================================== Phase 9A: end chat and rating
from datetime import timedelta  # noqa: E402

from django.utils import timezone  # noqa: E402


class EndAndRatingTests(WidgetTestCase):
    def start(self):
        return self.say().data["conversation_id"]

    def end(self, cid, expect=200, key=None, origin=ORIGIN, visitor_id=VISITOR):
        headers = {"HTTP_ORIGIN": origin} if origin else {}
        r = self.visitor.post(reverse("public-end", args=[key or self.key, cid]), {"visitor_id": visitor_id}, format="json", **headers)
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def rate(self, cid, rating=5, expect=200, comment=None, visitor_id=VISITOR, origin=ORIGIN):
        body = {"visitor_id": visitor_id, "rating": rating}
        if comment is not None:
            body["comment"] = comment
        headers = {"HTTP_ORIGIN": origin} if origin else {}
        r = self.visitor.post(reverse("public-rating", args=[self.key, cid]), body, format="json", **headers)
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def test_ending_a_chat_closes_it_and_decides_the_outcome(self):
        cid = self.start()
        d = self.end(cid).data
        self.assertEqual(d, {"status": "ended", "outcome": "resolved"})
        conv = Conversation.objects.get(pk=cid)
        self.assertIsNotNone(conv.ended_at)
        self.assertEqual(self.end(cid).data, d)  # twice is harmless
        self.assertEqual(AgentLog.objects.filter(conversation=conv, event="conversation_ended").count(), 1)

    def test_an_ended_chat_cannot_continue_and_history_says_so(self):
        cid = self.start()
        self.end(cid)
        r = self.say(conversation_id=cid, expect=409)
        self.assertIn("has ended", r.data["detail"])
        h = self.visitor.get(reverse("public-history", args=[self.key, cid]), {"visitor_id": VISITOR}, HTTP_ORIGIN=ORIGIN)
        self.assertEqual(h.data["status"], "ended")
        self.assertEqual(len(h.data["messages"]), 2)  # the transcript is still readable

    def test_ending_a_handed_off_chat_keeps_the_handoff(self):
        Agent.objects.filter(pk=self.aid).update(handoff_config={"enabled": True, "method": "email", "email": "s@abc.com", "triggers": ["customer_requests_human"]})
        r = self.say("I want a real person")
        self.assertTrue(r.data["handoff"])
        d = self.end(r.data["conversation_id"]).data
        self.assertEqual(d, {"status": "handed_off", "outcome": "handoff"})

    def test_only_the_visitor_who_owns_the_chat_can_end_or_rate_it(self):
        cid = self.start()
        self.end(cid, visitor_id="w" * 24, expect=404)
        self.rate(cid, visitor_id="w" * 24, expect=404)
        self.assertIsNone(Conversation.objects.get(pk=cid).ended_at)
        self.assertIsNone(Conversation.objects.get(pk=cid).rating)

    def test_another_agents_chat_is_not_reachable(self):
        cid = self.start()
        second = self.ready_agent(name="Second", website=self.site)
        self.client.post(reverse("agent-publish", args=[second]))
        key = Agent.objects.get(pk=second).public_key
        self.end(cid, key=key, expect=404)

    def test_end_and_rating_follow_the_same_origin_and_availability_rules(self):
        cid = self.start()
        self.end(cid, origin="https://evil.com", expect=403)
        self.rate(cid, origin="https://evil.com", expect=403)
        self.end(cid, key="agt_nope", expect=404)
        self.set_status("paused")
        self.end(cid, expect=404)
        self.rate(cid, expect=404)

    def test_bad_visitor_ids_are_a_400(self):
        cid = self.start()
        self.end(cid, visitor_id="short", expect=400)
        self.rate(cid, visitor_id="short", expect=400)

    def test_rating_is_saved_with_a_comment_and_a_new_one_replaces_it(self):
        cid = self.start()
        self.assertEqual(self.rate(cid, 4, comment="  Quick answers  ").data, {"rating": 4})
        conv = Conversation.objects.get(pk=cid)
        self.assertEqual((conv.rating, conv.rating_comment), (4, "Quick answers"))
        self.rate(cid, 2)
        conv.refresh_from_db()
        self.assertEqual((conv.rating, conv.rating_comment), (2, ""))
        self.assertTrue(AgentLog.objects.filter(conversation=conv, event="rated", detail__rating=4).exists())

    def test_rating_works_after_the_chat_has_ended(self):
        cid = self.start()
        self.end(cid)
        self.rate(cid, 5)
        self.assertEqual(Conversation.objects.get(pk=cid).rating, 5)

    def test_ratings_must_be_one_to_five_and_comments_short(self):
        cid = self.start()
        for bad in (0, 6, -1, "x", None):
            with self.subTest(rating=bad):
                self.rate(cid, bad, expect=400)
        self.rate(cid, 3, comment="x" * 1001, expect=400)
        self.assertIsNone(Conversation.objects.get(pk=cid).rating)

    def test_a_chat_the_assistant_never_answered_cannot_be_rated(self):
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.side_effect = ProviderError("down")
            cid = self.say(expect=503).data["conversation_id"]
        self.rate(cid, 5, expect=409)

    def test_the_rating_shows_up_for_the_owner_in_the_dashboard(self):
        cid = self.start()
        self.rate(cid, 5, comment="Great")
        self.end(cid)
        row = self.client.get(reverse("conversation-list"), {"rated": "true", "min_rating": 5, "outcome": "resolved"}).data["results"][0]
        self.assertEqual((str(row["id"]), row["rating"], row["outcome"]), (str(cid), 5, "resolved"))
        detail = self.client.get(reverse("conversation-detail", args=[cid])).data
        self.assertEqual(detail["rating_comment"], "Great")

    def test_public_replies_do_not_leak_internals(self):
        cid = self.start()
        for body in (self.end(cid).data, self.rate(cid).data):
            self.assertLessEqual(set(body), {"status", "outcome", "rating"})

    def test_cors_preflight_for_the_new_routes_follows_the_allowed_domains(self):
        cid = self.start()
        for name in ("public-end", "public-rating"):
            url = reverse(name, args=[self.key, cid])
            ok = self.visitor.options(url, HTTP_ORIGIN=ORIGIN, HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST", HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type")
            self.assertEqual(ok["Access-Control-Allow-Origin"], ORIGIN, name)
            bad = self.visitor.options(url, HTTP_ORIGIN="https://evil.com", HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST", HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type")
            self.assertNotIn("Access-Control-Allow-Origin", bad, name)

    def test_the_new_routes_are_rate_limited(self):
        cid = self.start()
        with mock.patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"widget": "3/min"}):  # the chat above already used one
            self.end(cid)
            self.rate(cid, 5)
            self.end(cid, expect=429)

    def test_starting_a_new_chat_tidies_up_forgotten_ones_at_most_every_five_minutes(self):
        old = Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="widget", visitor_id="z" * 24)
        Conversation.objects.filter(pk=old.pk).update(started_at=timezone.now() - timedelta(days=3))
        self.say()
        self.assertEqual(Conversation.objects.get(pk=old.pk).outcome, "abandoned")
        again = Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="widget", visitor_id="y" * 24)
        Conversation.objects.filter(pk=again.pk).update(started_at=timezone.now() - timedelta(days=3))
        self.say(visitor_id="q" * 24)  # within five minutes: no new sweep
        self.assertIsNone(Conversation.objects.get(pk=again.pk).ended_at)


# =========================================================================== Phase 9B: the contact form
from django.core.cache import cache  # noqa: E402

from apps.conversations.models import Lead  # noqa: E402

FORM = {"enabled": True, "fields": ["name", "email", "phone"], "required_fields": ["name", "email"], "success_message": "Thanks, we will call you."}


class PublicLeadFormTests(WidgetTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.set_form(FORM)

    def set_form(self, cfg):
        r = self.client.patch(reverse("agent-detail", args=[self.aid]), {"lead_config": cfg}, format="json")
        self.assertEqual(r.status_code, 200, r.data)

    def submit(self, expect=201, key=None, origin=ORIGIN, visitor_id=VISITOR, **fields):
        body = {"visitor_id": visitor_id, **fields}
        headers = {"HTTP_ORIGIN": origin} if origin else {}
        r = self.visitor.post(reverse("public-lead", args=[key or self.key]), body, format="json", **headers)
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def test_config_tells_the_widget_what_to_show(self):
        lead = self.cfg().data["lead"]
        self.assertEqual((lead["enabled"], lead["fields"], lead["required_fields"], lead["success_message"]), (True, ["name", "email", "phone"], ["name", "email"], "Thanks, we will call you."))
        self.set_form({**FORM, "enabled": False})
        self.assertEqual(self.cfg().data["lead"], {"enabled": False})

    def test_a_valid_submission_creates_one_lead_tied_to_the_chat(self):
        cid = self.say().data["conversation_id"]
        r = self.submit(conversation_id=cid, name="ahmed khan", email="Ahmed@Example.com", phone="+92 311 3466774")
        self.assertEqual(r.data, {"message": "Thanks, we will call you."})
        lead = Lead.objects.get()
        self.assertEqual((lead.name, lead.email, lead.phone, lead.source), ("Ahmed Khan", "ahmed@example.com", "+923113466774", "chatbot"))
        self.assertEqual(str(lead.conversation_id), str(cid))
        conv = Conversation.objects.get(pk=cid)
        self.assertEqual(conv.visitor_email, "ahmed@example.com")
        self.assertTrue(AgentLog.objects.filter(conversation=conv, event="lead_captured").exists())

    def test_without_a_conversation_the_lead_still_saves(self):
        self.submit(name="Sara", email="s@x.com")
        self.assertIsNone(Lead.objects.get().conversation_id)

    def test_sending_again_updates_the_same_lead(self):
        cid = self.say().data["conversation_id"]
        self.submit(conversation_id=cid, name="Sara", email="s@x.com")
        r = self.submit(expect=200, conversation_id=cid, name="Sara", email="s@x.com", phone="0311 3466774")
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(Lead.objects.get().phone, "03113466774")
        self.assertEqual(r.data["message"], "Thanks, we will call you.")

    def test_validation_follows_the_agents_settings(self):
        r = self.submit(expect=400, name="Sara")
        self.assertIn("email", r.data)
        self.assertIn("email", self.submit(expect=400, name="Sara", email="nope").data)
        self.assertIn("phone", self.submit(expect=400, name="Sara", email="s@x.com", phone="12").data)
        self.assertIn("name", self.submit(expect=400, email="s@x.com").data)
        self.assertEqual(Lead.objects.count(), 0)
        self.set_form({"enabled": True, "fields": ["email"], "required_fields": []})
        self.assertEqual(self.submit(expect=400).status_code, 400)  # nothing filled in

    def test_fields_the_agent_does_not_collect_are_ignored(self):
        self.submit(name="Sara", email="s@x.com", phone="0311 3466774", company="Acme", requirements="spy")
        lead = Lead.objects.get()
        self.assertEqual((lead.company, lead.requirements), ("", ""))

    def test_an_agent_that_does_not_collect_leads_says_so(self):
        self.set_form({**FORM, "enabled": False})
        self.submit(expect=409, name="Sara", email="s@x.com")
        self.assertEqual(Lead.objects.count(), 0)

    def test_visitors_cannot_attach_a_lead_to_someone_elses_chat(self):
        cid = self.say().data["conversation_id"]
        self.submit(expect=404, conversation_id=cid, visitor_id="w" * 24, name="Mallory", email="m@x.com")
        self.submit(expect=404, conversation_id="00000000-0000-0000-0000-000000000000", name="Mallory", email="m@x.com")
        self.assertEqual(Lead.objects.count(), 0)

    def test_origin_availability_and_visitor_rules(self):
        self.submit(expect=403, origin="https://evil.com", name="S", email="s@x.com")
        self.submit(expect=404, key="agt_nonexistent", name="S", email="s@x.com")
        self.submit(expect=400, visitor_id="short", name="S", email="s@x.com")
        self.set_status("draft")
        self.submit(expect=404, name="S", email="s@x.com")
        self.assertEqual(Lead.objects.count(), 0)

    def test_the_form_is_capped_per_agent_per_hour(self):
        with override_settings(WIDGET_AGENT_HOURLY_LEADS=2):
            self.submit(name="A", email="a@x.com")
            self.submit(name="B", email="b@x.com")
            self.submit(expect=429, name="C", email="c@x.com")
        self.assertEqual(Lead.objects.count(), 2)

    def test_cors_headers_for_an_allowed_page_only(self):
        r = self.submit(name="S", email="s@x.com")
        self.assertEqual(r["Access-Control-Allow-Origin"], ORIGIN)
        pre = self.visitor.options(reverse("public-lead", args=[self.key]), HTTP_ORIGIN=ORIGIN, HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
        self.assertIn(pre.status_code, (200, 204))
        self.assertEqual(pre["Access-Control-Allow-Origin"], ORIGIN)
