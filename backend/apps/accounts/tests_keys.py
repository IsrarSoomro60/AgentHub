import csv
import io
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.tests import auth
from apps.agents.models import Agent
from apps.agents.tests import AgentAPITestCase
from apps.conversations.models import AgentLog, Conversation, Lead, Message

from . import plans
from .apikeys import ApiKeyThrottle, key_allows
from .models import APIKey, Organization, Plan

ALL = ["agents:read", "chat", "conversations:write", "leads:write", "analytics:read"]


class KeyTestCase(AgentAPITestCase):
    def setUp(self):
        super().setUp()
        self.aid = self.ready_agent()
        self.org_b = Organization.objects.get(name="Beta")

    def key(self, scopes=ALL, org=None, name="CRM"):
        obj, raw = APIKey.generate(org or self.org_a, name, scopes)
        return obj, raw

    def caller(self, raw=None, header="bearer"):
        c = APIClient()
        if raw:
            c.credentials(**({"HTTP_AUTHORIZATION": f"Bearer {raw}"} if header == "bearer" else {"HTTP_X_API_KEY": raw}))
        return c

    def conv(self, org=None, agent=None):
        return Conversation.objects.create(organization=org or self.org_a, agent_id=agent or self.aid, channel="widget")


class KeyManagementTests(KeyTestCase):
    def create(self, expect=201, **body):
        body.setdefault("name", "Zapier")
        body.setdefault("scopes", ["leads:read"])
        r = self.client.post(reverse("api-key-list"), body, format="json")
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def test_the_full_key_is_shown_once_and_never_stored(self):
        r = self.create(scopes=["leads:read", "analytics:read", "leads:read"])
        raw = r.data["key"]
        self.assertTrue(raw.startswith("sk_"))
        self.assertEqual((r.data["status"], r.data["scopes"], r.data["prefix"]), ("active", ["analytics:read", "leads:read"], raw[:10]))
        stored = APIKey.objects.get()
        self.assertNotIn(raw, (stored.key_hash, stored.prefix, stored.name))
        self.assertEqual(stored.key_hash, APIKey.hash_key(raw))
        for response in (self.client.get(reverse("api-key-list")), self.client.get(reverse("api-key-detail", args=[stored.pk]))):
            self.assertNotIn(raw, str(response.data))
            self.assertNotIn("key", response.data["results"][0] if "results" in response.data else response.data)
        self.assertEqual(self.create(name="Another").data["key"] != raw, True)

    def test_validation(self):
        for body in ({"name": "  "}, {"name": ""}, {"scopes": []}, {"scopes": ["admin"]}, {"scopes": ["leads:read", "nope"]}, {"scopes": "leads:read"}):
            with self.subTest(body=body):
                self.create(expect=400, **body)
        self.assertEqual(APIKey.objects.count(), 0)

    def test_the_number_of_active_keys_is_limited_and_revoking_frees_a_slot(self):
        with override_settings(API_KEYS_MAX_PER_ORG=2):
            first = self.create(name="a").data["id"]
            self.create(name="b")
            self.create(expect=400, name="c")
            self.client.delete(reverse("api-key-detail", args=[first]))
            self.create(name="c")

    def test_only_owners_and_admins_can_manage_keys(self):
        k, _ = self.key()
        for email, role, expect in (("v@a.com", "viewer", 403), ("m@a.com", "member", 403), ("ad@a.com", "admin", 200)):
            self.login(email, role)
            self.assertEqual(self.client.get(reverse("api-key-list")).status_code, expect, role)
            self.assertEqual(self.client.delete(reverse("api-key-detail", args=[k.pk])).status_code, 204 if expect == 200 else 403, role)
            if expect == 200:
                break
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("api-key-list")).status_code, 401)

    def test_patch_renames_and_changes_scopes_but_not_a_revoked_key(self):
        k, _ = self.key(["leads:read"])
        r = self.client.patch(reverse("api-key-detail", args=[k.pk]), {"name": "Renamed", "scopes": ["chat"], "prefix": "hacked", "key_hash": "x"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        k.refresh_from_db()
        self.assertEqual((k.name, k.scopes), ("Renamed", ["chat"]))
        self.assertNotEqual(k.prefix, "hacked")
        self.assertNotEqual(k.key_hash, "x")
        self.assertEqual(self.client.patch(reverse("api-key-detail", args=[k.pk]), {"scopes": ["bogus"]}, format="json").status_code, 400)
        self.client.delete(reverse("api-key-detail", args=[k.pk]))
        self.assertEqual(self.client.patch(reverse("api-key-detail", args=[k.pk]), {"name": "Late"}, format="json").status_code, 400)

    def test_delete_revokes_and_keeps_the_record_and_is_repeatable(self):
        k, raw = self.key()
        self.assertEqual(self.client.delete(reverse("api-key-detail", args=[k.pk])).status_code, 204)
        stamp = APIKey.objects.get(pk=k.pk).revoked_at
        self.assertIsNotNone(stamp)
        self.assertEqual(self.client.delete(reverse("api-key-detail", args=[k.pk])).status_code, 204)
        self.assertEqual(APIKey.objects.get(pk=k.pk).revoked_at, stamp)
        self.assertEqual(self.client.get(reverse("api-key-list")).data["results"][0]["status"], "revoked")
        self.assertEqual(self.caller(raw).get(reverse("conversation-list")).status_code, 401)

    def test_status_filter(self):
        a, _ = self.key(name="a"); b, _ = self.key(name="b")  # fmt: skip
        self.client.delete(reverse("api-key-detail", args=[b.pk]))
        names = lambda **q: {r["name"] for r in self.client.get(reverse("api-key-list"), q).data["results"]}  # noqa: E731
        self.assertEqual((names(), names(status="active"), names(status="revoked")), ({"a", "b"}, {"a"}, {"b"}))
        self.assertEqual(self.client.get(reverse("api-key-list"), {"status": "x"}).status_code, 400)

    def test_other_organizations_cannot_see_or_touch_keys(self):
        k, _ = self.key()
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.client.get(reverse("api-key-list")).data["count"], 0)
        self.assertEqual(self.client.get(reverse("api-key-detail", args=[k.pk])).status_code, 404)
        self.assertEqual(self.client.delete(reverse("api-key-detail", args=[k.pk])).status_code, 404)
        self.assertEqual(self.client.patch(reverse("api-key-detail", args=[k.pk]), {"name": "x"}, format="json").status_code, 404)
        self.assertIsNone(APIKey.objects.get(pk=k.pk).revoked_at)

    def test_a_key_cannot_manage_keys(self):
        _, raw = self.key(["leads:write", "analytics:read", "conversations:write", "agents:read", "chat"])
        c = self.caller(raw)
        self.assertEqual(c.get(reverse("api-key-list")).status_code, 403)
        self.assertEqual(c.post(reverse("api-key-list"), {"name": "mine", "scopes": ["chat"]}, format="json").status_code, 403)
        self.assertEqual(APIKey.objects.count(), 1)


class KeyAuthenticationTests(KeyTestCase):
    def test_both_headers_work(self):
        _, raw = self.key()
        for header in ("bearer", "x-api-key"):
            self.assertEqual(self.caller(raw, header).get(reverse("conversation-list")).status_code, 200, header)

    def test_bad_keys_are_unauthorized(self):
        k, raw = self.key()
        for bad in ("sk_" + "x" * 40, raw[:-1] + ("A" if raw[-1] != "A" else "B"), raw[:12], "sk_", "garbage"):
            with self.subTest(bad=bad[:14]):
                for header in ("bearer", "x-api-key"):
                    r = self.caller(bad, header).get(reverse("conversation-list"))
                    self.assertEqual(r.status_code, 401, (header, r.status_code))
        self.assertEqual(self.caller().get(reverse("conversation-list")).status_code, 401)

    def test_a_key_of_a_deactivated_organization_stops_working(self):
        _, raw = self.key()
        Organization.objects.filter(pk=self.org_a.pk).update(is_active=False)
        self.assertEqual(self.caller(raw).get(reverse("conversation-list")).status_code, 401)

    def test_people_logging_in_are_not_affected(self):
        self.assertEqual(self.client.get(reverse("conversation-list")).status_code, 200)
        c = APIClient(); c.credentials(HTTP_AUTHORIZATION="Bearer not.a.token")  # fmt: skip
        self.assertEqual(c.get(reverse("conversation-list")).status_code, 401)

    def test_a_key_sees_only_its_own_organization(self):
        mine, theirs = self.conv(), self.conv(org=self.org_b, agent=self._beta_agent())
        _, raw_a = self.key()
        _, raw_b = self.key(org=self.org_b)
        ids = lambda raw: {r["id"] for r in self.caller(raw).get(reverse("conversation-list")).data["results"]}  # noqa: E731
        self.assertEqual(ids(raw_a), {str(mine.pk)})
        self.assertEqual(ids(raw_b), {str(theirs.pk)})
        self.assertEqual(self.caller(raw_a).get(reverse("conversation-detail", args=[theirs.pk])).status_code, 404)

    def _beta_agent(self):
        auth(self.client, self.b["tokens"])
        site = self.client.post(reverse("website-list"), {"name": "B", "url": "https://b.com"}, format="json").data["id"]
        agent = self.client.post(reverse("agent-list"), {"website": site, "name": "Beta bot"}, format="json").data["id"]
        auth(self.client, self.a["tokens"])
        return agent

    def test_last_used_is_recorded_but_not_on_every_request(self):
        k, raw = self.key()
        self.assertIsNone(k.last_used_at)
        c = self.caller(raw)
        c.get(reverse("conversation-list"))
        first = APIKey.objects.get(pk=k.pk).last_used_at
        self.assertIsNotNone(first)
        c.get(reverse("conversation-list"))
        self.assertEqual(APIKey.objects.get(pk=k.pk).last_used_at, first)
        APIKey.objects.filter(pk=k.pk).update(last_used_at=timezone.now() - timedelta(minutes=5))
        c.get(reverse("conversation-list"))
        self.assertGreater(APIKey.objects.get(pk=k.pk).last_used_at, timezone.now() - timedelta(minutes=1))

    def test_scope_logic(self):
        self.assertTrue(key_allows(["leads:write"], "leads:read"))
        self.assertTrue(key_allows(["leads:read"], "leads:read"))
        self.assertFalse(key_allows(["leads:read"], "leads:write"))
        self.assertFalse(key_allows(["leads:write"], "conversations:read"))
        self.assertFalse(key_allows(["chat"], "chat:read"))
        self.assertFalse(key_allows([], "leads:read"))


class KeyScopeTests(KeyTestCase):
    def statuses(self, scopes):
        _, raw = self.key(scopes)
        c = self.caller(raw)
        conv = self.conv()
        Conversation.objects.filter(pk=conv.pk).update(channel="playground")  # only test conversations can be deleted
        lead = Lead.objects.create(organization=self.org_a, agent_id=self.aid, name="Ahmed", email="a@x.com")
        return {
            "conversations list": c.get(reverse("conversation-list")).status_code,
            "conversations patch": c.patch(reverse("conversation-detail", args=[conv.pk]), {"summary": "x"}, format="json").status_code,
            "conversations delete": c.delete(reverse("conversation-detail", args=[conv.pk])).status_code,
            "leads list": c.get(reverse("lead-list")).status_code,
            "leads export": c.get(reverse("lead-export")).status_code,
            "leads create": c.post(reverse("lead-list"), {"agent": self.aid, "name": "New"}, format="json").status_code,
            "leads patch": c.patch(reverse("lead-detail", args=[lead.pk]), {"company": "Z"}, format="json").status_code,
            "leads delete": c.delete(reverse("lead-detail", args=[lead.pk])).status_code,
            "agents list": c.get(reverse("agent-list")).status_code,
            "agent detail": c.get(reverse("agent-detail", args=[self.aid])).status_code,
            "overview": c.get(reverse("analytics-overview")).status_code,
            "dashboard": c.get(reverse("dashboard")).status_code,
            "chat": c.post(reverse("agent-chat", args=[self.aid]), {"message": "Do you ship worldwide?"}, format="json").status_code,
        }

    def test_read_scopes_allow_reading_only(self):
        s = self.statuses(["leads:read", "conversations:read"])
        self.assertEqual({k for k, v in s.items() if v < 300}, {"conversations list", "leads list", "leads export"})
        self.assertTrue(all(v == 403 for k, v in s.items() if k not in ("conversations list", "leads list", "leads export")), s)

    def test_write_scopes_include_reading(self):
        s = self.statuses(["leads:write", "conversations:write"])
        self.assertEqual({k for k, v in s.items() if v < 300}, {"conversations list", "conversations patch", "conversations delete", "leads list", "leads export", "leads create", "leads patch", "leads delete"})

    def test_analytics_agents_and_chat_scopes(self):
        s = self.statuses(["analytics:read", "agents:read", "chat"])
        self.assertEqual({k for k, v in s.items() if v < 300}, {"overview", "dashboard", "agents list", "agent detail", "chat"})

    def test_a_key_with_no_matching_scope_gets_nothing(self):
        s = self.statuses(["chat"])
        self.assertEqual({k for k, v in s.items() if v < 300}, {"chat"})

    def test_everything_else_refuses_keys_even_with_every_scope(self):
        from .apikeys import SCOPES

        _, raw = self.key(list(SCOPES))
        c = self.caller(raw)
        for method, name, args in (
            ("get", "me", []), ("patch", "me", []), ("get", "organization", []), ("get", "member-list", []), ("get", "plan", []),
            ("get", "website-list", []), ("post", "website-list", []), ("get", "knowledge-source-list", []), ("post", "agent-list", []),
            ("post", "agent-publish", [self.aid]), ("post", "agent-duplicate", [self.aid]), ("delete", "agent-detail", [self.aid]),
            ("patch", "agent-detail", [self.aid]), ("post", "agent-rotate-key", [self.aid]), ("post", "call-start", [self.aid]),
            ("get", "agent-logs", [self.aid]), ("post", "change-password", []), ("get", "provider-list", []) if False else ("get", "me", []),
        ):  # fmt: skip
            with self.subTest(name=name, method=method):
                r = getattr(c, method)(reverse(name, args=args), {}, format="json")
                self.assertIn(r.status_code, (401, 403, 404, 405), (name, r.status_code))
        self.assertEqual(Agent.objects.count(), 1)

    def test_the_agent_list_hides_nothing_from_the_organization_but_is_scoped_to_it(self):
        self.make(name="Second")
        _, raw = self.key(["agents:read"])
        self.assertEqual(self.caller(raw).get(reverse("agent-list")).data["count"], 2)
        auth(self.client, self.b["tokens"])
        _, raw_b = self.key(["agents:read"], org=self.org_b)
        self.assertEqual(self.caller(raw_b).get(reverse("agent-list")).data["count"], 0)


class KeyActionTests(KeyTestCase):
    def test_chat_through_a_key_is_an_api_conversation_owned_by_that_key(self):
        k, raw = self.key(["chat", "conversations:read"])
        c = self.caller(raw)
        first = c.post(reverse("agent-chat", args=[self.aid]), {"message": "Do you ship worldwide?"}, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        conv = Conversation.objects.get(pk=first.data["conversation_id"])
        self.assertEqual((conv.channel, conv.visitor_id, conv.visitor_name), ("api", f"key:{k.pk}", "CRM"))
        again = c.post(reverse("agent-chat", args=[self.aid]), {"message": "Thanks", "conversation_id": str(conv.pk)}, format="json")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(Conversation.objects.count(), 1)
        listed = c.get(reverse("conversation-list"), {"channel": "api"}).data["results"]
        self.assertEqual([r["id"] for r in listed], [str(conv.pk)])
        # another key, and the people in the dashboard, cannot continue it
        _, other = self.key(["chat"], name="Other")
        self.assertEqual(self.caller(other).post(reverse("agent-chat", args=[self.aid]), {"message": "hi", "conversation_id": str(conv.pk)}, format="json").status_code, 404)
        self.assertEqual(self.client.post(reverse("agent-chat", args=[self.aid]), {"message": "hi", "conversation_id": str(conv.pk)}, format="json").status_code, 404)

    def test_a_key_cannot_chat_with_another_organizations_agent(self):
        _, raw = self.key(["chat"], org=self.org_b)
        self.assertEqual(self.caller(raw).post(reverse("agent-chat", args=[self.aid]), {"message": "hi"}, format="json").status_code, 404)

    def test_dashboard_testing_still_uses_the_playground_channel(self):
        r = self.client.post(reverse("agent-chat", args=[self.aid]), {"message": "Do you ship worldwide?"}, format="json")
        self.assertEqual(Conversation.objects.get(pk=r.data["conversation_id"]).channel, "playground")

    def test_leads_created_through_a_key_are_logged_with_the_key(self):
        k, raw = self.key(["leads:write"])
        r = self.caller(raw).post(reverse("lead-list"), {"agent": self.aid, "name": "From CRM", "email": "c@x.com"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["source"], "manual")
        self.assertEqual(AgentLog.objects.get(event="lead_added_manually").detail["by"], f"key:{k.prefix}")

    def test_a_key_cannot_name_another_organizations_agent_for_a_lead(self):
        _, raw = self.key(["leads:write"], org=self.org_b)
        self.assertEqual(self.caller(raw).post(reverse("lead-list"), {"agent": self.aid, "name": "X"}, format="json").status_code, 400)

    def test_leads_export_through_a_key(self):
        Lead.objects.create(organization=self.org_a, agent_id=self.aid, name="=BAD()", email="a@x.com")
        _, raw = self.key(["leads:read"])
        r = self.caller(raw).get(reverse("lead-export"))
        self.assertEqual(r.status_code, 200)
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        self.assertEqual(rows[1][1], "'=BAD()")

    def test_each_key_has_its_own_rate_limit(self):
        _, raw1 = self.key(name="one")
        _, raw2 = self.key(name="two")
        cache.clear()
        with mock.patch.dict(ApiKeyThrottle.THROTTLE_RATES, {"api_key": "3/min"}):
            c1 = self.caller(raw1)
            codes = [c1.get(reverse("conversation-list")).status_code for _ in range(5)]
            self.assertEqual(codes, [200, 200, 200, 429, 429])
            self.assertEqual(self.caller(raw2).get(reverse("conversation-list")).status_code, 200)
            for _ in range(6):  # people are not limited by a key's allowance
                self.assertEqual(self.client.get(reverse("conversation-list")).status_code, 200)


class PlanTestCase(KeyTestCase):
    def set_limits(self, **limits):
        Plan.objects.filter(pk=self.org_a.plan_id).update(limits=limits)
        self.org_a.refresh_from_db()
        cache.clear()

    def report(self):
        r = self.client.get(reverse("plan"))
        self.assertEqual(r.status_code, 200, r.data)
        return {i["key"]: i for i in r.data["items"]}, r.data


class PlanReportTests(PlanTestCase):
    def test_new_accounts_are_on_the_free_plan_and_usage_is_reported(self):
        items, data = self.report()
        self.assertEqual((data["plan"]["code"], data["enforced"]), ("free", False))
        self.assertEqual([i for i in items], ["agents", "websites", "messages_per_month", "voice_minutes"])
        self.assertEqual((items["agents"]["used"], items["agents"]["limit"], items["websites"]["used"]), (1, 2, 1))

    def test_statuses_ok_near_reached_and_unlimited(self):
        self.set_limits(agents=5, websites=1, messages_per_month=10)
        self.make(name="One"); self.make(name="Two"); self.make(name="Three"); self.make(name="Four")  # fmt: skip
        items, _ = self.report()
        self.assertEqual((items["agents"]["used"], items["agents"]["status"], items["agents"]["remaining"], items["agents"]["percent"]), (5, "reached", 0, 100.0))  # ready agent + four
        self.assertEqual(items["websites"]["status"], "reached")
        self.assertEqual((items["messages_per_month"]["status"], items["messages_per_month"]["percent"]), ("ok", 0.0))
        self.assertEqual((items["voice_minutes"]["status"], items["voice_minutes"]["limit"], items["voice_minutes"]["remaining"], items["voice_minutes"]["percent"]), ("unlimited", None, None, None))
        self.set_limits(agents=6)
        self.assertEqual(self.report()[0]["agents"]["status"], "near")
        self.set_limits(agents=100)
        self.assertEqual(self.report()[0]["agents"]["status"], "ok")

    def test_eighty_percent_is_already_near(self):
        self.set_limits(agents=5)
        self.make(name="Two"); self.make(name="Three"); self.make(name="Four")  # fmt: skip
        item = self.report()[0]["agents"]
        self.assertEqual((item["used"], item["percent"], item["status"]), (4, 80.0, "near"))

    def test_archived_agents_do_not_count(self):
        self.set_limits(agents=3)
        extra = self.make(name="Gone").data["id"]
        self.assertEqual(self.report()[0]["agents"]["used"], 2)
        self.client.post(reverse("agent-archive", args=[extra]))
        self.assertEqual(self.report()[0]["agents"]["used"], 1)

    def test_messages_and_voice_minutes_count_from_the_first_of_the_month(self):
        self.set_limits(messages_per_month=100, voice_minutes=100)
        c = self.conv()
        now = timezone.now()
        first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)  # worked out here, not with the code under test
        for when in (now, first, first - timedelta(seconds=1)):
            m = Message.objects.create(organization=self.org_a, conversation=c, role="user", content="hi")
            Message.objects.filter(pk=m.pk).update(created_at=when)
        Message.objects.create(organization=self.org_a, conversation=c, role="assistant", content="answer")
        v = Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="voice", duration_seconds=150)
        old = Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="voice", duration_seconds=6000)
        Conversation.objects.filter(pk=old.pk).update(started_at=first - timedelta(days=1))
        Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="widget", duration_seconds=9999)
        items, data = self.report()
        self.assertEqual((items["messages_per_month"]["used"], items["voice_minutes"]["used"]), (2, 2.5))
        self.assertEqual(data["month_start"], first.date().isoformat())
        self.assertTrue(v.pk)

    def test_an_organization_without_a_plan_or_a_limit_is_unlimited(self):
        Organization.objects.filter(pk=self.org_a.pk).update(plan=None)
        items, data = self.report()
        self.assertIsNone(data["plan"])
        self.assertTrue(all(i["status"] == "unlimited" for i in items.values()))
        self.set_limits()  # (a plan without limits for a different org does nothing here)

    def test_only_members_of_the_organization_see_it(self):
        self.login("v@a.com", "viewer")
        self.assertEqual(self.client.get(reverse("plan")).status_code, 200)
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("plan")).status_code, 401)
        auth(self.client, self.b["tokens"])
        items = {i["key"]: i["used"] for i in self.client.get(reverse("plan")).data["items"]}
        self.assertEqual((items["agents"], items["websites"]), (0, 0))  # their own usage, not Alpha's

    def test_junk_limits_are_ignored(self):
        self.set_limits(agents="many", websites=True, messages_per_month=None)
        items, _ = self.report()
        self.assertTrue(all(i["status"] == "unlimited" for i in items.values()))


@override_settings(PLAN_LIMITS_ENFORCED=True)
class PlanEnforcementTests(PlanTestCase):
    def test_creating_agents_stops_at_the_limit_with_a_clear_message(self):
        self.set_limits(agents=2)
        self.make(name="Second")
        r = self.make(expect=402, name="Third")
        self.assertIn("allows 2 agents", r.data["detail"])
        self.assertEqual(Agent.objects.count(), 2)

    def test_duplicating_and_restoring_count_too(self):
        self.set_limits(agents=2)
        second = self.make(name="Second").data["id"]
        self.assertEqual(self.client.post(reverse("agent-duplicate", args=[self.aid]), {}, format="json").status_code, 402)
        self.client.post(reverse("agent-archive", args=[second]))
        self.assertEqual(self.client.post(reverse("agent-duplicate", args=[self.aid]), {}, format="json").status_code, 201)  # a slot was free
        self.assertEqual(self.client.post(reverse("agent-restore", args=[second])).status_code, 402)

    def test_archiving_frees_a_slot(self):
        self.set_limits(agents=1)
        self.make(expect=402, name="Blocked")
        self.client.post(reverse("agent-archive", args=[self.aid]))
        self.make(name="Allowed")

    def test_websites_stop_at_the_limit(self):
        self.set_limits(websites=1)
        r = self.client.post(reverse("website-list"), {"name": "Two", "url": "https://two.com"}, format="json")
        self.assertEqual(r.status_code, 402)
        self.set_limits(websites=2)
        self.assertEqual(self.client.post(reverse("website-list"), {"name": "Two", "url": "https://two.com"}, format="json").status_code, 201)

    def test_chat_stops_at_the_message_limit_and_says_so(self):
        self.set_limits(messages_per_month=2)
        self.client.post(reverse("agent-chat", args=[self.aid]), {"message": "Do you ship worldwide?"}, format="json")
        r1 = self.client.post(reverse("agent-chat", args=[self.aid]), {"message": "And to Karachi?"}, format="json")
        self.assertEqual(r1.status_code, 200)
        cache.clear()
        r = self.client.post(reverse("agent-chat", args=[self.aid]), {"message": "One more"}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertIn("monthly message limit", r.data["detail"])
        self.assertTrue(AgentLog.objects.filter(event="plan_limit_reached", level="warning").exists())
        self.assertEqual(Message.objects.filter(content="One more").count(), 0)

    def test_the_visitors_of_a_published_widget_are_stopped_too(self):
        self.client.post(reverse("agent-publish", args=[self.aid]))
        key = Agent.objects.get(pk=self.aid).public_key
        self.set_limits(messages_per_month=1)
        visitor = APIClient()
        send = lambda text: visitor.post(reverse("public-chat", args=[key]), {"message": text, "visitor_id": "v" * 24}, format="json")  # noqa: E731
        self.assertEqual(send("Do you ship worldwide?").status_code, 200)
        cache.clear()
        r = send("And again?")
        self.assertEqual(r.status_code, 503)
        self.assertIn("monthly message limit", r.data["detail"])

    def test_the_message_count_is_cached_for_a_minute(self):
        self.set_limits(messages_per_month=1)
        with mock.patch("apps.accounts.plans._count_messages", return_value=0) as counter:
            plans.check_messages(self.org_a)
            plans.check_messages(self.org_a)
            self.assertEqual(counter.call_count, 1)

    def test_calls_stop_at_the_voice_minute_limit(self):
        Agent.objects.filter(pk=self.aid).update(agent_type="voice")
        self.set_limits(voice_minutes=1)
        Conversation.objects.create(organization=self.org_a, agent_id=self.aid, channel="voice", duration_seconds=60)
        r = self.client.post(reverse("call-start", args=[self.aid]), {}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertIn("call limit", r.data["detail"])
        self.set_limits(voice_minutes=2)
        self.assertEqual(self.client.post(reverse("call-start", args=[self.aid]), {}, format="json").status_code, 201)

    def test_no_plan_or_no_limit_means_nothing_is_blocked(self):
        Organization.objects.filter(pk=self.org_a.pk).update(plan=None)
        self.org_a.refresh_from_db()
        for i in range(4):
            self.make(name=f"A{i}")
        self.set_limits(websites=1)  # (the plan row is not this org's any more)
        self.assertEqual(Agent.objects.count(), 5)

    def test_a_limit_of_zero_blocks_everything_of_that_kind(self):
        self.set_limits(agents=0)
        self.make(expect=402, name="None allowed")

    def test_other_organizations_are_not_affected_by_this_ones_usage(self):
        self.set_limits(agents=1)
        auth(self.client, self.b["tokens"])
        site = self.client.post(reverse("website-list"), {"name": "B", "url": "https://b.com"}, format="json").data["id"]
        self.assertEqual(self.client.post(reverse("agent-list"), {"website": site, "name": "Beta one"}, format="json").status_code, 201)

    def test_editing_and_chatting_with_existing_agents_still_works_over_the_limit(self):
        self.set_limits(agents=1)
        self.assertEqual(self.client.patch(reverse("agent-detail", args=[self.aid]), {"description": "x"}, format="json").status_code, 200)


class PlanDefaultsTests(PlanTestCase):
    def test_nothing_is_blocked_unless_enforcement_is_switched_on(self):
        self.set_limits(agents=1, websites=1, messages_per_month=1, voice_minutes=1)
        self.make(name="Over the limit")
        self.assertEqual(self.client.post(reverse("website-list"), {"name": "Two", "url": "https://two.com"}, format="json").status_code, 201)
        for text in ("Do you ship worldwide?", "Again", "And again"):
            self.assertEqual(self.client.post(reverse("agent-chat", args=[self.aid]), {"message": text}, format="json").status_code, 200)
