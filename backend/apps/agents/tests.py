from unittest import mock

from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import Membership, Organization, User
from apps.accounts.tests import PASSWORD, BaseAPITestCase, auth, register
from apps.conversations.models import AgentLog

from .models import Agent

SITE = {"name": "ABC Tech", "url": "https://abc.com", "company_name": "ABC Technologies", "allowed_domains": ["abc.com"]}


class AgentAPITestCase(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.a = register(self.client, "a@a.com", "Alpha").data
        self.b = register(self.client, "b@b.com", "Beta").data
        self.client.credentials()
        auth(self.client, self.a["tokens"])
        self.org_a = Organization.objects.get(name="Alpha")
        self.site = self.client.post(reverse("website-list"), SITE, format="json").data["id"]

    # helpers
    def make(self, expect=201, **over):
        body = {"website": self.site, "name": "Support Bot", **over}
        r = self.client.post(reverse("agent-list"), body, format="json")
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def url(self, name, agent_id):
        return reverse(f"agent-{name}", args=[agent_id])

    def add_knowledge(self, agent_id=None):
        kb = Agent.objects.get(pk=agent_id).knowledge_bases.first().pk if agent_id else None
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                reverse("knowledge-source-list"),
                {"knowledge_base": kb, "source_type": "text", "text_content": "We ship worldwide within five days."},
                format="json",
            )
        self.assertEqual(r.status_code, 201, r.data)

    def ready_agent(self, **over):
        aid = self.make(**over).data["id"]
        self.add_knowledge(aid)
        return aid

    def login(self, email, role):
        Membership.objects.create(user=User.objects.create_user(email, PASSWORD), organization=self.org_a, role=role)
        tokens = self.client.post(reverse("login"), {"email": email, "password": PASSWORD}, format="json").data["tokens"]
        auth(self.client, tokens)


class CreateAndDefaultsTests(AgentAPITestCase):
    def test_minimal_create_fills_sensible_defaults(self):
        d = self.make().data
        self.assertEqual(d["status"], "draft")
        self.assertEqual(d["agent_type"], "chatbot")
        self.assertIn("ABC Technologies", d["system_instructions"])
        self.assertIn("ABC Technologies", d["welcome_message"])
        self.assertEqual(d["llm_provider"], "demo")
        self.assertEqual(d["model"], "demo")
        self.assertEqual(d["website_name"], "ABC Tech")
        self.assertEqual(d["conversations_count"], 0)
        for key in ("handoff_config", "lead_config", "widget_config", "voice_config"):
            self.assertTrue(d[key], key)
        self.assertEqual(d["widget_config"]["theme"]["primary_color"], "#2563EB")
        self.assertTrue(AgentLog.objects.filter(agent_id=d["id"], event="created").exists())

    def test_knowledge_base_of_the_website_is_attached_by_default(self):
        d = self.make().data
        self.assertEqual(len(d["knowledge_bases"]), 1)

    def test_explicit_empty_knowledge_bases_is_respected(self):
        self.assertEqual(self.make(knowledge_bases=[]).data["knowledge_bases"], [])

    def test_voice_agent_gets_voice_instructions(self):
        d = self.make(agent_type="voice").data
        self.assertTrue(d["voice_config"]["greeting"])
        self.assertNotEqual(d["system_instructions"], self.make(name="Other").data["system_instructions"])

    def test_validation_table(self):
        cases = {
            "temperature": ({"temperature": 1.5}, "temperature"),
            "max_tokens": ({"max_tokens": 10}, "max_tokens"),
            "language": ({"language": "english!"}, "language"),
            "agent_type": ({"agent_type": "robot"}, "agent_type"),
            "provider": ({"llm_provider": "skynet"}, "llm_provider"),
            "model chars": ({"llm_provider": "openai", "model": "bad model!"}, "model"),
            "faqs": ({"faqs": [{"question": "q only"}]}, "faqs"),
            "handoff unknown key": ({"handoff_config": {"bogus": 1}}, "handoff_config"),
            "handoff email needed": ({"handoff_config": {"enabled": True, "method": "email"}}, "handoff_config"),
            "widget colour": ({"widget_config": {"theme": {"primary_color": "blue"}}}, "widget_config"),
            "lead required subset": ({"lead_config": {"fields": ["name"], "required_fields": ["email"]}}, "lead_config"),
            "voice speed": ({"voice_config": {"speed": 9}}, "voice_config"),
            "voice provider": ({"voice_config": {"tts_provider": "nope"}}, "voice_config"),
            "crm internal url": ({"handoff_config": {"crm_webhook_url": "http://127.0.0.1/hook"}}, "handoff_config"),
        }
        for label, (body, field) in cases.items():
            with self.subTest(label):
                r = self.make(expect=400, name=f"n-{label}", **body)
                self.assertIn(field, r.data)

    def test_name_is_required_and_unique_per_website_ignoring_case(self):
        self.assertEqual(self.client.post(reverse("agent-list"), {"website": self.site}, format="json").status_code, 400)
        self.make(name="Helper")
        self.assertIn("name", self.make(expect=400, name="  helper".strip().upper()).data)
        other_site = self.client.post(reverse("website-list"), {"name": "Two", "url": "https://two.com"}, format="json").data["id"]
        self.make(website=other_site, name="Helper")  # same name on another website is fine

    def test_status_cannot_be_set_directly(self):
        d = self.make(status="published").data
        self.assertEqual(d["status"], "draft")


class UpdateTests(AgentAPITestCase):
    def test_patch_merges_nested_settings_and_put_replaces(self):
        aid = self.make(widget_config={"size": "large", "position": "bottom-left"}).data["id"]
        r = self.client.patch(self.url("detail", aid), {"widget_config": {"size": "small"}}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["widget_config"]["size"], "small")
        self.assertEqual(r.data["widget_config"]["position"], "bottom-left")  # kept
        r = self.client.patch(self.url("detail", aid), {"widget_config": {"position": None}}, format="json")
        self.assertEqual(r.data["widget_config"]["position"], "bottom-right")  # null resets to default
        self.assertEqual(r.data["widget_config"]["size"], "small")
        full = self.client.get(self.url("detail", aid)).data
        full["widget_config"] = {"size": "large"}
        r = self.client.put(self.url("detail", aid), full, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["widget_config"]["size"], "large")
        self.assertEqual(r.data["widget_config"]["position"], "bottom-right")

    def test_changing_provider_resets_model_to_that_providers_default(self):
        aid = self.make().data["id"]
        with override_settings(AI_PROVIDERS={"openai": {"api_key": "sk-test"}}):
            r = self.client.patch(self.url("detail", aid), {"llm_provider": "openai"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["llm_provider"], "openai")
        self.assertNotEqual(r.data["model"], "demo")
        r = self.client.patch(self.url("detail", aid), {"model": "gpt-9-turbo"}, format="json")
        self.assertEqual(r.data["model"], "gpt-9-turbo")  # any valid id is accepted
        r = self.client.patch(self.url("detail", aid), {"llm_provider": "demo"}, format="json")
        self.assertEqual(r.data["model"], "demo")

    def test_voice_provider_change_resets_its_model_and_voice(self):
        aid = self.make(agent_type="voice").data["id"]
        before = self.client.get(self.url("detail", aid)).data["voice_config"]
        other = "openai" if before["tts_provider"] != "openai" else "elevenlabs"
        r = self.client.patch(self.url("detail", aid), {"voice_config": {"tts_provider": other}}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["voice_config"]["tts_provider"], other)
        self.assertNotEqual(r.data["voice_config"]["tts_voice"], before["tts_voice"])
        self.assertEqual(r.data["voice_config"]["greeting"], before["greeting"])  # untouched

    def test_website_and_type_are_locked(self):
        aid = self.make().data["id"]
        other = self.client.post(reverse("website-list"), {"name": "Two", "url": "https://two.com"}, format="json").data["id"]
        r = self.client.patch(self.url("detail", aid), {"website": other}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("website", r.data)
        r = self.client.patch(self.url("detail", aid), {"agent_type": "voice"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("agent_type", r.data)
        agent = Agent.objects.get(pk=aid)
        self.assertEqual((str(agent.website_id), agent.agent_type), (self.site, "chatbot"))
        same = self.client.patch(self.url("detail", aid), {"agent_type": "chatbot", "website": self.site}, format="json")
        self.assertEqual(same.status_code, 200)

    def test_rename_to_taken_name_is_rejected_but_own_name_is_fine(self):
        a = self.make(name="One").data["id"]
        self.make(name="Two")
        self.assertIn("name", self.client.patch(self.url("detail", a), {"name": "two"}, format="json").data)
        self.assertEqual(self.client.patch(self.url("detail", a), {"name": "ONE"}, format="json").status_code, 200)

    def test_archived_agent_cannot_be_edited(self):
        aid = self.make().data["id"]
        self.client.post(self.url("archive", aid))
        self.assertEqual(self.client.patch(self.url("detail", aid), {"description": "x"}, format="json").status_code, 409)

    def test_update_is_logged(self):
        aid = self.make().data["id"]
        self.client.patch(self.url("detail", aid), {"description": "x"}, format="json")
        self.assertTrue(AgentLog.objects.filter(agent_id=aid, event="updated").exists())


class LifecycleTests(AgentAPITestCase):
    def test_full_flow(self):
        aid = self.ready_agent()
        self.assertEqual(self.client.post(self.url("test", aid)).data["status"], "testing")
        d = self.client.post(self.url("publish", aid)).data
        self.assertEqual(d["status"], "published")
        first = d["published_at"]
        self.assertIsNotNone(first)
        self.assertEqual(self.client.post(self.url("pause", aid)).data["status"], "paused")
        self.assertEqual(self.client.post(self.url("publish", aid)).data["published_at"], first)  # set on first publish only
        self.assertEqual(self.client.post(self.url("archive", aid)).data["status"], "archived")
        self.assertEqual(self.client.post(self.url("restore", aid)).data["status"], "draft")
        events = list(AgentLog.objects.filter(agent_id=aid, event="status_changed").values_list("detail__to_status", flat=True))
        self.assertEqual(sorted(events), sorted(["testing", "published", "paused", "published", "archived", "draft"]))

    def test_publish_twice_is_a_harmless_no_op(self):
        aid = self.ready_agent()
        self.client.post(self.url("publish", aid))
        before = AgentLog.objects.filter(agent_id=aid, event="status_changed").count()
        self.assertEqual(self.client.post(self.url("publish", aid)).status_code, 200)
        self.assertEqual(AgentLog.objects.filter(agent_id=aid, event="status_changed").count(), before)

    def test_invalid_transitions_are_conflicts(self):
        aid = self.ready_agent()
        self.client.post(self.url("publish", aid))
        self.assertEqual(self.client.post(self.url("test", aid)).status_code, 409)  # published -> testing
        self.client.post(self.url("archive", aid))
        self.assertEqual(self.client.post(self.url("publish", aid)).status_code, 409)  # must restore first
        self.assertEqual(self.client.post(self.url("restore", aid)).status_code, 200)
        self.assertEqual(self.client.post(self.url("restore", aid)).status_code, 409)  # not archived any more

    def test_publish_is_blocked_until_ready(self):
        aid = self.make(knowledge_bases=[]).data["id"]
        r = self.client.post(self.url("publish", aid))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["errors"][0]["code"], "no_knowledge")
        self.assertEqual(Agent.objects.get(pk=aid).status, "draft")
        self.client.patch(self.url("detail", aid), {"business_information": "We sell widgets."}, format="json")
        self.assertEqual(self.client.post(self.url("publish", aid)).status_code, 200)

    def test_readiness_reports_errors_and_warnings(self):
        aid = self.make().data["id"]
        r = self.client.get(self.url("readiness", aid)).data
        self.assertFalse(r["ready"])  # website knowledge not indexed yet, no business information
        self.add_knowledge(aid)
        r = self.client.get(self.url("readiness", aid)).data
        self.assertTrue(r["ready"], r)
        codes = {w["code"] for w in r["warnings"]}
        self.assertIn("demo_model", codes)
        self.assertIn("no_handoff", codes)

    def test_unconfigured_real_provider_blocks_publish(self):
        aid = self.ready_agent()
        with override_settings(AI_PROVIDERS={"openai": {"api_key": "sk-x"}}):
            self.client.patch(self.url("detail", aid), {"llm_provider": "openai"}, format="json")
        r = self.client.post(self.url("publish", aid))  # key is gone again
        self.assertEqual(r.status_code, 400)
        self.assertIn("llm_not_configured", [e["code"] for e in r.data["errors"]])

    def test_voice_calls_are_available_so_there_is_no_pending_warning(self):
        aid = self.ready_agent(agent_type="voice")
        codes = {w["code"] for w in self.client.get(self.url("readiness", aid)).data["warnings"]}
        self.assertNotIn("voice_pending", codes)

    def test_duplicate_copies_configuration_into_a_new_draft(self):
        aid = self.ready_agent(widget_config={"size": "large"}, faqs=[{"question": "Q", "answer": "A"}])
        self.client.post(self.url("publish", aid))
        r = self.client.post(self.url("duplicate", aid), {}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["name"], "Support Bot (copy)")
        self.assertEqual(r.data["status"], "draft")
        self.assertIsNone(r.data["published_at"])
        self.assertEqual(r.data["widget_config"]["size"], "large")
        self.assertEqual(r.data["faqs"], [{"question": "Q", "answer": "A"}])
        self.assertEqual(r.data["knowledge_bases"], self.client.get(self.url("detail", aid)).data["knowledge_bases"])
        again = self.client.post(self.url("duplicate", aid), {}, format="json")
        self.assertEqual(again.data["name"], "Support Bot (copy) 2")
        self.assertEqual(self.client.post(self.url("duplicate", aid), {"name": "support bot"}, format="json").status_code, 400)
        named = self.client.post(self.url("duplicate", aid), {"name": "Sales Bot"}, format="json")
        self.assertEqual(named.data["name"], "Sales Bot")

    def test_copy_does_not_share_settings_with_the_original(self):
        aid = self.make(widget_config={"size": "large"}).data["id"]
        copy_id = self.client.post(self.url("duplicate", aid), {}, format="json").data["id"]
        self.client.patch(self.url("detail", copy_id), {"widget_config": {"size": "small"}}, format="json")
        self.assertEqual(self.client.get(self.url("detail", aid)).data["widget_config"]["size"], "large")

    def test_restore_conflicts_when_the_name_was_reused(self):
        aid = self.make(name="Bot").data["id"]
        self.client.post(self.url("archive", aid))
        self.make(name="Bot")  # name is free while archived
        self.assertEqual(self.client.post(self.url("restore", aid)).status_code, 409)
        self.assertEqual(Agent.objects.get(pk=aid).status, "archived")


class ListAndDeleteTests(AgentAPITestCase):
    def test_list_filters_and_archived_visibility(self):
        a = self.make(name="A").data["id"]
        self.make(name="B", agent_type="voice")
        c = self.make(name="C").data["id"]
        self.client.post(self.url("archive", c))
        lst = lambda q="": self.client.get(reverse("agent-list") + q)  # noqa: E731
        self.assertEqual(lst().data["count"], 2)
        self.assertEqual(lst("?include_archived=true").data["count"], 3)
        self.assertEqual([x["id"] for x in lst("?status=archived").data["results"]], [c])
        self.assertEqual(lst("?agent_type=voice").data["count"], 1)
        self.assertEqual(lst(f"?website={self.site}").data["count"], 2)
        self.assertEqual(lst("?search=A").data["count"], 1)
        self.assertEqual(lst("?status=nope").status_code, 400)
        self.assertEqual(lst("?agent_type=nope").status_code, 400)
        self.assertEqual(lst("?website=not-a-uuid").status_code, 400)
        self.assertIn(a, [x["id"] for x in lst("?ordering=name").data["results"]])

    def test_delete_rules(self):
        aid = self.ready_agent()
        self.client.post(self.url("publish", aid))
        self.assertEqual(self.client.delete(self.url("detail", aid)).status_code, 409)
        self.client.post(self.url("pause", aid))
        self.assertEqual(self.client.delete(self.url("detail", aid)).status_code, 204)
        self.assertFalse(Agent.objects.filter(pk=aid).exists())
        self.assertFalse(AgentLog.objects.filter(agent_id=aid).exists())  # logs go with the agent

    def test_deleting_a_website_removes_its_agents(self):
        self.make()
        self.assertEqual(self.client.delete(reverse("website-detail", args=[self.site])).status_code, 204)
        self.assertEqual(Agent.objects.count(), 0)

    def test_logs_endpoint_is_paginated_newest_first(self):
        aid = self.make().data["id"]
        self.client.post(self.url("test", aid))
        r = self.client.get(self.url("logs", aid))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["count"], 2)
        self.assertEqual(r.data["results"][0]["event"], "status_changed")


class TenantAndRoleTests(AgentAPITestCase):
    def test_other_organization_sees_nothing_and_cannot_touch_anything(self):
        aid = self.ready_agent()
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.client.get(reverse("agent-list")).data["count"], 0)
        self.assertEqual(self.client.get(self.url("detail", aid)).status_code, 404)
        for name in ("test", "publish", "pause", "archive", "restore", "duplicate"):
            with self.subTest(action=name):
                self.assertEqual(self.client.post(self.url(name, aid), {}, format="json").status_code, 404)
        for name in ("readiness", "logs"):
            self.assertEqual(self.client.get(self.url(name, aid)).status_code, 404)
        self.assertEqual(self.client.patch(self.url("detail", aid), {"name": "x"}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(self.url("detail", aid)).status_code, 404)
        self.assertEqual(Agent.objects.get(pk=aid).status, "draft")

    def test_cannot_use_another_organizations_website_or_knowledge_base(self):
        auth(self.client, self.b["tokens"])
        r = self.client.post(reverse("agent-list"), {"website": self.site, "name": "Sneaky"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("website", r.data)
        own_site = self.client.post(reverse("website-list"), {"name": "B", "url": "https://b.com"}, format="json").data["id"]
        foreign_kb = Agent.objects.get(pk=self.make_in_a()).knowledge_bases.first().pk
        r = self.client.post(reverse("agent-list"), {"website": own_site, "name": "X", "knowledge_bases": [str(foreign_kb)]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("knowledge_bases", r.data)

    def make_in_a(self):
        tokens = self.a["tokens"]
        auth(self.client, tokens)
        aid = self.make().data["id"]
        auth(self.client, self.b["tokens"])
        return aid

    def test_roles(self):
        aid = self.ready_agent()
        self.login("viewer@a.com", "viewer")
        self.assertEqual(self.client.get(reverse("agent-list")).status_code, 200)
        self.assertEqual(self.client.get(self.url("readiness", aid)).status_code, 200)
        self.assertEqual(self.client.get(self.url("logs", aid)).status_code, 200)
        self.assertEqual(self.client.post(reverse("agent-list"), {"website": self.site, "name": "V"}, format="json").status_code, 403)
        self.assertEqual(self.client.post(self.url("test", aid)).status_code, 403)

        self.login("member@a.com", "member")
        self.assertEqual(self.make(name="M").status_code, 201)
        self.assertEqual(self.client.post(self.url("test", aid)).status_code, 200)
        self.assertEqual(self.client.post(self.url("publish", aid)).status_code, 403)  # going live needs an admin
        self.assertEqual(self.client.delete(self.url("detail", aid)).status_code, 403)

        self.login("admin@a.com", "admin")
        self.assertEqual(self.client.post(self.url("publish", aid)).status_code, 200)
        self.login("member2@a.com", "member")
        self.assertEqual(self.client.post(self.url("pause", aid)).status_code, 403)  # leaving live needs an admin too
        self.assertEqual(self.client.post(self.url("archive", aid)).status_code, 403)
        self.assertEqual(Agent.objects.get(pk=aid).status, "published")
        self.login("admin2@a.com", "admin")
        self.assertEqual(self.client.post(self.url("pause", aid)).status_code, 200)
        self.assertEqual(self.client.delete(self.url("detail", aid)).status_code, 204)

    def test_requires_authentication(self):
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("agent-list")).status_code, 401)


class VoicePreviewTests(AgentAPITestCase):
    def setUp(self):
        super().setUp()
        self.vid = self.make(name="Phone Bot", agent_type="voice").data["id"]

    def preview(self, agent=None, expect=200, **body):
        r = self.client.post(reverse("agent-voice-preview", args=[agent or self.vid]), body, format="json")
        self.assertEqual(r.status_code, expect, getattr(r, "data", r.content[:80]))
        return r

    def test_plays_the_greeting_with_the_demo_voice(self):
        r = self.preview()
        self.assertEqual(r["Content-Type"], "audio/wav")
        self.assertEqual(r["Cache-Control"], "no-store")
        self.assertEqual(r.content[:4], b"RIFF")
        self.assertTrue(AgentLog.objects.filter(agent_id=self.vid, event="voice_preview").exists())

    def test_uses_the_agents_voice_settings(self):
        self.client.patch(reverse("agent-detail", args=[self.vid]), {"voice_config": {"tts_provider": "openai", "speed": 1.4}}, format="json")
        from apps.providers.base import SpeechResult

        with override_settings(AI_PROVIDERS={"openai": {"api_key": "sk-test-000000"}}), mock.patch("apps.agents.views.get_tts_provider") as get:
            get.return_value.synthesize.return_value = SpeechResult(audio=b"MP3", content_type="audio/mpeg", latency_ms=12)
            r = self.preview(text="Good morning")
        self.assertEqual(get.call_args.args[0], "openai")
        call = get.return_value.synthesize.call_args
        self.assertEqual(call.args[0], "Good morning")
        self.assertEqual((call.kwargs["voice"], call.kwargs["speed"], call.kwargs["model"]), ("alloy", 1.4, "tts-1"))
        self.assertEqual((r.content, r["Content-Type"], r["X-Latency-Ms"]), (b"MP3", "audio/mpeg", "12"))

    def test_chatbots_have_no_voice(self):
        chat = self.make(name="Chat Only").data["id"]
        self.assertIn("no voice", self.preview(agent=chat, expect=409).data["detail"])

    def test_validation(self):
        self.preview(text="x" * 301, expect=400)

    def test_provider_without_a_key_is_a_helpful_503(self):
        self.client.patch(reverse("agent-detail", args=[self.vid]), {"voice_config": {"tts_provider": "elevenlabs"}}, format="json")
        r = self.preview(expect=503)
        self.assertIn("No API key", r.data["detail"])
        self.assertTrue(AgentLog.objects.filter(agent_id=self.vid, event="voice_preview_failed", level="error").exists())

    def test_provider_failure_is_reported_safely(self):
        from apps.providers.base import ProviderError

        with mock.patch("apps.agents.views.get_tts_provider") as get:
            get.return_value.synthesize.side_effect = ProviderError("ElevenLabs is having problems right now.", detail="xi-secret-key")
            r = self.preview(expect=503)
        self.assertNotIn("xi-secret", str(r.data))

    def test_roles_and_isolation(self):
        self.login("viewer@a.com", "viewer")
        self.preview(expect=403)  # every preview costs speech usage
        self.login("member@a.com", "member")
        self.preview()
        auth(self.client, self.b["tokens"])
        self.preview(expect=404)
        self.client.credentials()
        self.assertEqual(self.client.post(reverse("agent-voice-preview", args=[self.vid]), {}, format="json").status_code, 401)

    def test_is_rate_limited(self):
        from rest_framework.throttling import ScopedRateThrottle

        with mock.patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"voice": "2/min"}):
            self.preview()
            self.preview()
            self.preview(expect=429)

    def test_other_actions_are_not_throttled_by_the_voice_scope(self):
        from rest_framework.throttling import ScopedRateThrottle

        with mock.patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"voice": "1/min"}):
            for _ in range(3):
                self.assertEqual(self.client.get(reverse("agent-detail", args=[self.vid])).status_code, 200)


class VoiceReadinessTests(AgentAPITestCase):
    def codes(self, aid):
        r = self.client.get(reverse("agent-readiness", args=[aid])).data
        return {e["code"] for e in r["errors"]}, {w["code"] for w in r["warnings"]}

    def test_demo_speech_providers_warn(self):
        aid = self.make(agent_type="voice").data["id"]
        errors, warnings = self.codes(aid)
        self.assertTrue({"demo_stt", "demo_tts"} <= warnings)
        self.assertFalse({"stt_not_configured", "tts_not_configured"} & errors)

    def test_real_provider_without_a_key_blocks_publishing(self):
        aid = self.make(agent_type="voice", voice_config={"stt_provider": "deepgram", "tts_provider": "azure"}).data["id"]
        errors, warnings = self.codes(aid)
        self.assertTrue({"stt_not_configured", "tts_not_configured"} <= errors)
        self.assertFalse({"demo_stt", "demo_tts"} & warnings)

    def test_keys_make_it_ready(self):
        aid = self.make(agent_type="voice", voice_config={"stt_provider": "deepgram", "tts_provider": "elevenlabs"}).data["id"]
        keys = {"deepgram": {"api_key": "dg-000000"}, "elevenlabs": {"api_key": "el-000000"}}
        with override_settings(AI_PROVIDERS=keys):
            errors, _ = self.codes(aid)
        self.assertFalse({"stt_not_configured", "tts_not_configured", "stt_unavailable", "tts_unavailable"} & errors)
