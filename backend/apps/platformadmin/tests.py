from datetime import datetime, time, timedelta, timezone as dt_timezone

from django.core import mail  # noqa: F401
from django.urls import reverse
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import APIKey, Membership, Organization, Plan, User
from apps.accounts.tests import PASSWORD, auth, register
from apps.agents.models import Agent
from apps.agents.tests import AgentAPITestCase
from apps.conversations.models import AgentLog, Conversation, Lead, Message
from apps.core.models import PlatformLog, ProviderConfig

from . import sysconfig
from .models import SystemSetting

LISTS = (
    "platform-user-list", "platform-organization-list", "platform-plan-list", "platform-website-list", "platform-agent-list",
    "platform-conversation-list", "platform-api-key-list", "platform-provider-list", "platform-log-list", "platform-agent-log-list",
    "platform-overview", "platform-usage", "platform-errors", "platform-settings",
)  # fmt: skip


class PlatformTestCase(AgentAPITestCase):
    def setUp(self):
        super().setUp()
        self.admin_user = User.objects.create_superuser("root@platform.com", PASSWORD)
        self.owner_tokens = self.a["tokens"]
        self.admin_tokens = self.client.post(reverse("login"), {"email": "root@platform.com", "password": PASSWORD}, format="json").data["tokens"]
        self.as_admin()
        self.beta = Organization.objects.get(name="Beta")

    def as_admin(self):
        self.client.credentials()
        auth(self.client, self.admin_tokens)

    def as_owner(self):
        self.client.credentials()
        auth(self.client, self.owner_tokens)

    def get(self, name, *args, expect=200, **params):
        r = self.client.get(reverse(name, args=args), params)
        self.assertEqual(r.status_code, expect, getattr(r, "data", r.content))
        return r.data

    def post(self, name, *args, expect=200, body=None):
        r = self.client.post(reverse(name, args=args), body or {}, format="json")
        self.assertEqual(r.status_code, expect, getattr(r, "data", r.content))
        return r.data

    def patch(self, name, *args, expect=200, body=None):
        r = self.client.patch(reverse(name, args=args), body or {}, format="json")
        self.assertEqual(r.status_code, expect, getattr(r, "data", r.content))
        return r.data

    def audit(self, text):
        return PlatformLog.objects.filter(source="platform_admin", message__contains=text)

    def alpha_agent(self, name="Alpha bot"):
        self.as_owner()
        aid = self.make(name=name).data["id"]
        self.as_admin()
        return aid

    def beta_agent(self):
        auth(self.client, self.b["tokens"])
        site = self.client.post(reverse("website-list"), {"name": "B Site", "url": "https://b.com"}, format="json").data["id"]
        aid = self.client.post(reverse("agent-list"), {"website": site, "name": "Beta bot"}, format="json").data["id"]
        self.as_admin()
        return aid

    def conv(self, org, agent_id, ago=0, channel="widget", **fields):
        c = Conversation.objects.create(organization=org, agent_id=agent_id, channel=channel, **fields)
        Conversation.objects.filter(pk=c.pk).update(started_at=datetime.combine(timezone.now().date() - timedelta(days=ago), time(12), tzinfo=dt_timezone.utc))
        return c


class AccessTests(PlatformTestCase):
    def test_the_platform_admin_can_open_everything(self):
        for name in LISTS:
            with self.subTest(name):
                self.get(name)

    def test_everyone_else_is_refused_everywhere(self):
        staff = User.objects.create_user("staff@platform.com", PASSWORD, is_staff=True)  # Django staff is not enough
        staff_tokens = self.client.post(reverse("login"), {"email": "staff@platform.com", "password": PASSWORD}, format="json").data["tokens"]
        self.assertTrue(staff.is_staff)
        _, raw = APIKey.generate(self.org_a, "all", ["agents:read", "chat", "conversations:read", "conversations:write", "leads:read", "leads:write", "analytics:read"])
        who = {"owner": lambda: (self.client.credentials(), auth(self.client, self.owner_tokens)), "staff": lambda: (self.client.credentials(), auth(self.client, staff_tokens)),
               "api key": lambda: self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}"), "nobody": lambda: self.client.credentials()}  # fmt: skip
        for label, switch in who.items():
            switch()
            for name in LISTS:
                with self.subTest(who=label, url=name):
                    self.assertIn(self.client.get(reverse(name)).status_code, (401, 403))
            for name, args in (("platform-user-suspend", [self.admin_user.pk]), ("platform-organization-suspend", [self.org_a.pk])):
                with self.subTest(who=label, url=name):
                    self.assertIn(self.client.post(reverse(name, args=args)).status_code, (401, 403))
            for call, name in ((self.client.post, "platform-plan-list"), (self.client.post, "platform-provider-list"), (self.client.patch, "platform-settings")):
                with self.subTest(who=label, write=name):
                    self.assertIn(call(reverse(name), {"code": "x", "signups_enabled": False}, format="json").status_code, (401, 403))
        self.assertTrue(sysconfig.get("signups_enabled"))

    def test_a_suspended_admin_is_refused(self):
        User.objects.filter(pk=self.admin_user.pk).update(is_active=False)
        self.assertEqual(self.client.get(reverse("platform-overview")).status_code, 401)

    def test_organization_ownership_gives_no_platform_powers(self):
        self.as_owner()
        self.assertEqual(self.client.get(reverse("platform-user-list")).status_code, 403)


class UserTests(PlatformTestCase):
    def test_list_detail_and_filters(self):
        d = self.get("platform-user-list")
        self.assertEqual(d["count"], 3)
        row = next(r for r in d["results"] if r["email"] == "a@a.com")
        self.assertEqual(row["organizations"], [{"id": str(self.org_a.pk), "name": "Alpha", "role": "owner"}])
        self.assertNotIn("password", str(d))
        self.assertEqual({r["email"] for r in self.get("platform-user-list", search="a@a")["results"]}, {"a@a.com"})
        self.assertEqual({r["email"] for r in self.get("platform-user-list", organization=str(self.beta.pk))["results"]}, {"b@b.com"})
        self.assertEqual({r["email"] for r in self.get("platform-user-list", is_superuser="true")["results"]}, {"root@platform.com"})
        User.objects.filter(email="b@b.com").update(is_active=False)
        self.assertEqual({r["email"] for r in self.get("platform-user-list", is_active="false")["results"]}, {"b@b.com"})
        self.assertEqual([r["email"] for r in self.get("platform-user-list", ordering="email")["results"]], ["a@a.com", "b@b.com", "root@platform.com"])
        self.assertEqual(self.get("platform-user-detail", row["id"])["email"], "a@a.com")
        for bad in ({"ordering": "password"}, {"is_active": "maybe"}, {"organization": "x"}, {"date_from": "soon"}):
            self.get("platform-user-list", expect=400, **bad)

    def test_suspending_ends_sessions_and_blocks_login_and_is_recorded(self):
        victim = User.objects.get(email="a@a.com")
        self.assertEqual(self.get("platform-user-detail", victim.pk)["is_active"], True)
        d = self.post("platform-user-suspend", victim.pk)
        self.assertFalse(d["is_active"])
        self.assertEqual(len(self.audit("Suspended user a@a.com")), 1)
        self.assertTrue(OutstandingToken.objects.filter(user=victim).exists())
        self.assertFalse(OutstandingToken.objects.filter(user=victim, blacklistedtoken__isnull=True).exists())  # every session is ended
        self.client.credentials()
        self.assertEqual(self.client.post(reverse("login"), {"email": "a@a.com", "password": PASSWORD}, format="json").status_code, 401)
        auth(self.client, self.owner_tokens)
        self.assertEqual(self.client.get(reverse("agent-list")).status_code, 401)  # the access token they already held
        self.assertEqual(self.client.post(reverse("token-refresh"), {"refresh": self.owner_tokens["refresh"]}, format="json").status_code, 401)

    def test_suspending_twice_changes_nothing_and_unsuspending_restores(self):
        victim = User.objects.get(email="a@a.com")
        self.post("platform-user-suspend", victim.pk)
        self.post("platform-user-suspend", victim.pk)
        self.assertEqual(self.audit("Suspended user").count(), 1)
        self.assertTrue(self.post("platform-user-unsuspend", victim.pk)["is_active"])
        self.post("platform-user-unsuspend", victim.pk)
        self.assertEqual(self.audit("Unsuspended user").count(), 1)
        self.client.credentials()
        self.assertEqual(self.client.post(reverse("login"), {"email": "a@a.com", "password": PASSWORD}, format="json").status_code, 200)

    def test_you_cannot_suspend_yourself_or_another_platform_admin(self):
        self.assertIn("yourself", str(self.post("platform-user-suspend", self.admin_user.pk, expect=400)))
        other = User.objects.create_superuser("root2@platform.com", PASSWORD)
        self.post("platform-user-suspend", other.pk, expect=400)
        self.assertTrue(User.objects.get(pk=other.pk).is_active)

    def test_unknown_user_is_a_404(self):
        self.post("platform-user-suspend", "00000000-0000-0000-0000-000000000000", expect=404)


class OrganizationTests(PlatformTestCase):
    def test_counts_are_not_multiplied_by_each_other(self):
        for i in range(3):
            aid = self.alpha_agent(f"Agent {i}")
        for _ in range(4):
            self.conv(self.org_a, aid)
        Membership.objects.create(user=User.objects.create_user("m@a.com", PASSWORD), organization=self.org_a, role="member")
        row = next(r for r in self.get("platform-organization-list")["results"] if r["name"] == "Alpha")
        self.assertEqual((row["members_count"], row["websites_count"], row["agents_count"], row["conversations_count"]), (2, 1, 3, 4))
        self.assertEqual(row["plan"]["code"], "free")
        other = next(r for r in self.get("platform-organization-list")["results"] if r["name"] == "Beta")
        self.assertEqual((other["members_count"], other["agents_count"], other["conversations_count"]), (1, 0, 0))

    def test_filters_and_detail(self):
        Organization.objects.filter(pk=self.beta.pk).update(is_active=False, plan=None)
        self.assertEqual([r["name"] for r in self.get("platform-organization-list", is_active="false")["results"]], ["Beta"])
        self.assertEqual([r["name"] for r in self.get("platform-organization-list", plan="none")["results"]], ["Beta"])
        self.assertEqual([r["name"] for r in self.get("platform-organization-list", plan="free")["results"]], ["Alpha"])
        self.assertEqual([r["name"] for r in self.get("platform-organization-list", search="alph")["results"]], ["Alpha"])
        d = self.get("platform-organization-detail", self.org_a.pk)
        self.assertEqual(d["members"][0]["email"], "a@a.com")
        self.assertEqual({i["key"] for i in d["usage"]["items"]}, {"agents", "websites", "messages_per_month", "voice_minutes"})
        self.get("platform-organization-list", expect=400, ordering="secret")

    def test_changing_the_plan(self):
        d = self.patch("platform-organization-detail", self.org_a.pk, body={"plan": "pro"})
        self.assertEqual(d["plan"]["code"], "pro")
        self.assertEqual(len(self.audit("Changed plan of Alpha")), 1)
        self.assertEqual(PlatformLog.objects.get(message__contains="Changed plan of Alpha").context["old"], "free")
        self.assertIsNone(self.patch("platform-organization-detail", self.org_a.pk, body={"plan": None})["plan"])
        Plan.objects.filter(code="business").update(is_active=False)
        for bad in ("nonsense", "business"):
            self.patch("platform-organization-detail", self.org_a.pk, expect=400, body={"plan": bad})
        self.assertEqual(self.client.put(reverse("platform-organization-detail", args=[self.org_a.pk]), {"plan": "pro"}, format="json").status_code, 405)

    def test_suspending_an_organization_switches_everything_off_and_back_on(self):
        self.as_owner()
        aid = self.ready_agent()
        self.client.post(reverse("agent-publish", args=[aid]))
        key = Agent.objects.get(pk=aid).public_key
        _, raw = APIKey.generate(self.org_a, "crm", ["agents:read"])
        visitor = APIClient()
        url = reverse("public-config", args=[key])
        self.assertEqual(visitor.get(url, HTTP_ORIGIN="https://abc.com").status_code, 200)
        self.assertEqual(APIClient().get(reverse("agent-list"), HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 200)
        self.as_admin()
        self.assertFalse(self.post("platform-organization-suspend", self.org_a.pk)["is_active"])
        self.assertEqual(len(self.audit("Suspended organization Alpha")), 1)
        self.assertEqual(visitor.get(url, HTTP_ORIGIN="https://abc.com").status_code, 404)  # the widget stops
        self.assertEqual(APIClient().get(reverse("agent-list"), HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 401)  # and so do keys
        self.as_owner()
        self.assertEqual(self.client.get(reverse("agent-list")).status_code, 403)  # and the people in it
        self.as_admin()
        self.post("platform-organization-suspend", self.org_a.pk)
        self.assertEqual(self.audit("Suspended organization").count(), 1)
        self.assertTrue(self.post("platform-organization-unsuspend", self.org_a.pk)["is_active"])
        self.assertEqual(visitor.get(url, HTTP_ORIGIN="https://abc.com").status_code, 200)
        self.as_owner()
        self.assertEqual(self.client.get(reverse("agent-list")).status_code, 200)


class PlanTests(PlatformTestCase):
    def test_create_update_and_validation(self):
        r = self.client.post(reverse("platform-plan-list"), {"code": "team", "name": "Team", "limits": {"agents": 5, "voice_minutes": 0}, "price_monthly": "19.00"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(len(self.audit("Created plan team")), 1)
        plan = Plan.objects.get(code="team")
        self.patch("platform-plan-detail", plan.pk, body={"limits": {"agents": 8}})
        self.assertEqual(Plan.objects.get(code="team").limits, {"agents": 8})
        for body in ({"limits": {"seats": 3}}, {"limits": {"agents": -1}}, {"limits": {"agents": True}}, {"limits": {"agents": "ten"}}, {"limits": [1]}, {"price_monthly": "-1"}):
            self.patch("platform-plan-detail", plan.pk, expect=400, body=body)
        self.assertEqual(self.client.post(reverse("platform-plan-list"), {"code": "team", "name": "Dup"}, format="json").status_code, 400)
        self.patch("platform-plan-detail", plan.pk, expect=400, body={"code": "renamed"})

    def test_list_counts_organizations(self):
        rows = {r["code"]: r for r in self.get("platform-plan-list")["results"]}
        self.assertEqual(rows["free"]["organizations_count"], 2)
        self.assertEqual(rows["pro"]["organizations_count"], 0)

    def test_the_default_plan_and_plans_in_use_are_protected(self):
        free = Plan.objects.get(code="free")
        self.client.delete(reverse("platform-plan-detail", args=[free.pk]))
        self.assertTrue(Plan.objects.filter(code="free").exists())
        self.assertEqual(self.client.delete(reverse("platform-plan-detail", args=[free.pk])).status_code, 409)
        self.patch("platform-plan-detail", free.pk, expect=400, body={"is_active": False})
        team = Plan.objects.create(code="team", name="Team")
        self.patch("platform-settings", body={"default_plan_code": "team"})
        self.assertEqual(self.client.delete(reverse("platform-plan-detail", args=[team.pk])).status_code, 409)  # nobody is on it, but new accounts start there
        self.patch("platform-settings", body={"default_plan_code": "free"})
        self.assertEqual(self.client.delete(reverse("platform-plan-detail", args=[team.pk])).status_code, 204)
        pro = Plan.objects.get(code="pro")
        Organization.objects.filter(pk=self.org_a.pk).update(plan=pro)
        self.assertEqual(self.client.delete(reverse("platform-plan-detail", args=[pro.pk])).status_code, 409)
        Organization.objects.filter(pk=self.org_a.pk).update(plan=free)
        self.assertEqual(self.client.delete(reverse("platform-plan-detail", args=[pro.pk])).status_code, 204)
        self.assertEqual(len(self.audit("Deleted plan pro")), 1)


class WhatTheyBuiltTests(PlatformTestCase):
    def test_websites_agents_and_conversations_across_organizations(self):
        baid = self.beta_agent()
        aid = self.alpha_agent()
        self.conv(self.org_a, aid, channel="voice", handoff_requested=True)
        self.conv(self.beta, baid)
        sites = self.get("platform-website-list")["results"]
        self.assertEqual({(r["name"], r["organization"]["name"]) for r in sites}, {("ABC Tech", "Alpha"), ("B Site", "Beta")})
        self.assertEqual(self.get("platform-website-list", organization=str(self.beta.pk))["count"], 1)
        agents = {r["name"]: r for r in self.get("platform-agent-list")["results"]}
        self.assertEqual((agents["Alpha bot"]["conversations_count"], agents["Alpha bot"]["organization"]["name"]), (1, "Alpha"))
        self.assertEqual(self.get("platform-agent-list", status="published")["count"], 0)
        self.assertEqual(self.get("platform-agent-list", search="beta")["count"], 1)
        self.assertEqual(self.get("platform-agent-list", organization=str(self.org_a.pk), agent_type="chatbot")["count"], 1)
        convs = self.get("platform-conversation-list")
        self.assertEqual(convs["count"], 2)
        self.assertEqual(self.get("platform-conversation-list", channel="voice")["count"], 1)
        self.assertEqual(self.get("platform-conversation-list", handoff="true")["count"], 1)
        self.assertEqual(self.get("platform-conversation-list", organization=str(self.beta.pk))["count"], 1)
        self.get("platform-conversation-list", expect=400, channel="fax")

    def test_conversations_never_show_customer_content(self):
        aid = self.alpha_agent()
        c = self.conv(self.org_a, aid, visitor_name="Secret Name", visitor_email="secret@x.com", rating=5)
        Message.objects.create(organization=self.org_a, conversation=c, role="user", content="my private question")
        Lead.objects.create(organization=self.org_a, agent_id=aid, conversation=c, name="Lead Person", email="lead@x.com", phone="0311")
        self.as_admin()
        row = self.get("platform-conversation-list")["results"][0]
        detail = self.get("platform-conversation-detail", c.pk)
        for payload in (str(row), str(detail)):
            for secret in ("Secret Name", "secret@x.com", "my private question", "Lead Person", "lead@x.com", "0311"):
                self.assertNotIn(secret, payload)
        self.assertEqual((row["message_count"], row["rating"]), (1, 5))
        self.assertEqual(self.get("platform-api-key-list")["count"], 0)

    def test_pausing_an_agent(self):
        self.as_owner()
        aid = self.ready_agent()
        self.client.post(reverse("agent-publish", args=[aid]))
        self.as_admin()
        d = self.post("platform-agent-pause", aid)
        self.assertEqual(d["status"], "paused")
        self.assertEqual(len(self.audit("Paused agent")), 1)
        self.assertTrue(AgentLog.objects.filter(agent_id=aid, event="status_changed", detail__to_status="paused").exists())
        self.post("platform-agent-pause", aid)  # already paused: harmless
        draft = self.alpha_agent("Draft one")
        self.post("platform-agent-pause", draft, expect=409)

    def test_api_keys_listing_and_revoking(self):
        obj, raw = APIKey.generate(self.org_a, "crm", ["agents:read"])
        row = self.get("platform-api-key-list")["results"][0]
        self.assertEqual((row["prefix"], row["status"], row["organization"]["name"]), (raw[:10], "active", "Alpha"))
        self.assertNotIn(raw, str(row))
        self.assertNotIn("key_hash", row)
        self.assertEqual(APIClient().get(reverse("agent-list"), HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 200)
        self.assertEqual(self.post("platform-api-key-revoke", obj.pk)["status"], "revoked")
        self.post("platform-api-key-revoke", obj.pk)
        self.assertEqual(self.audit("Revoked API key").count(), 1)
        self.assertEqual(APIClient().get(reverse("agent-list"), HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 401)
        self.assertEqual(self.get("platform-api-key-list", status="active")["count"], 0)
        self.assertEqual(self.get("platform-api-key-list", status="revoked")["count"], 1)
        self.get("platform-api-key-list", expect=400, status="gone")


class ProviderTests(PlatformTestCase):
    def create(self, expect=201, **body):
        r = self.client.post(reverse("platform-provider-list"), {"kind": "llm", "name": "openai", **body}, format="json")
        self.assertEqual(r.status_code, expect, r.data)
        return r.data

    def test_a_row_changes_what_the_catalog_reports(self):
        from apps.providers.catalog import get_catalog

        d = self.create(is_enabled=False, display_name="OpenAI (paused)", config={"models": ["gpt-x", {"id": "gpt-y", "label": "Why"}]})
        info = next(i for i in get_catalog()["llm"] if i["name"] == "openai")
        self.assertFalse(info["enabled"])
        self.assertEqual(info["display_name"], "OpenAI (paused)")
        self.assertTrue({"gpt-x", "gpt-y"} <= {m["id"] for m in info["models"]})
        self.patch("platform-provider-detail", d["id"], body={"is_enabled": True})
        self.assertTrue(next(i for i in get_catalog()["llm"] if i["name"] == "openai")["enabled"])
        self.assertEqual(len(self.audit("provider settings llm:openai")), 2)

    def test_validation(self):
        self.create(expect=400, name="skynet")
        self.create(expect=400, kind="llm", name="deepgram")  # a speech provider is not an LLM
        self.create(expect=400, kind="video")
        self.create()
        self.create(expect=400)  # the same provider twice
        for config in ({"api_key": "sk-123"}, {"headers": {"Authorization": "x"}}, {"nested": [{"client_secret": "x"}]}, {"models": "gpt"}, {"models": [""]}, {"models": [{"label": "no id"}]}, {"models": ["m"] * 51}, []):
            with self.subTest(config=config):
                self.create(expect=400, kind="stt", name="deepgram", config=config)
        self.assertEqual(ProviderConfig.objects.count(), 1)

    def test_a_secret_cannot_be_added_later_either(self):
        row = self.create()
        self.patch("platform-provider-detail", row["id"], expect=400, body={"config": {"openai_api_key": "x"}})

    def test_only_one_default_per_kind(self):
        a = self.create(is_default=True)
        b = self.create(name="anthropic", is_default=True)
        c = self.create(kind="stt", name="deepgram", is_default=True)
        self.assertFalse(ProviderConfig.objects.get(pk=a["id"]).is_default)
        self.assertTrue(ProviderConfig.objects.get(pk=b["id"]).is_default)
        self.assertTrue(ProviderConfig.objects.get(pk=c["id"]).is_default)

    def test_list_filter_and_delete(self):
        a = self.create()
        self.create(kind="tts", name="elevenlabs")
        self.assertEqual(self.get("platform-provider-list")["count"], 2)
        self.assertEqual([r["name"] for r in self.get("platform-provider-list", kind="tts")["results"]], ["elevenlabs"])
        self.get("platform-provider-list", expect=400, kind="video")
        self.assertEqual(self.client.delete(reverse("platform-provider-detail", args=[a["id"]])).status_code, 204)
        self.assertEqual(len(self.audit("Removed provider settings llm:openai")), 1)
        self.client.patch(reverse("platform-provider-detail", args=[a["id"]]), {}, format="json")


class SettingsTests(PlatformTestCase):
    def reg(self, email="new@x.com"):
        self.client.credentials()
        return self.client.post(reverse("register"), {"email": email, "password": PASSWORD, "full_name": "N", "organization_name": f"Org {email}"}, format="json")

    def test_defaults_and_reading(self):
        d = {r["key"]: r for r in self.get("platform-settings")["settings"]}
        self.assertEqual((d["signups_enabled"]["value"], d["default_plan_code"]["value"]), (True, "free"))
        self.assertTrue(d["signups_enabled"]["description"])
        self.assertIsNone(d["signups_enabled"]["updated_at"])

    def test_closing_and_reopening_registration(self):
        self.patch("platform-settings", body={"signups_enabled": False})
        self.assertEqual(self.reg().status_code, 403)
        self.assertFalse(User.objects.filter(email="new@x.com").exists())
        self.client.credentials()
        self.assertEqual(self.client.post(reverse("login"), {"email": "a@a.com", "password": PASSWORD}, format="json").status_code, 200)  # existing accounts are fine
        self.as_admin()
        self.patch("platform-settings", body={"signups_enabled": True})
        self.assertEqual(self.reg().status_code, 201)

    def test_the_default_plan_is_used_for_new_organizations(self):
        self.patch("platform-settings", body={"default_plan_code": "pro"})
        r = self.reg()
        self.assertEqual(Organization.objects.get(name="Org new@x.com").plan.code, "pro")
        self.assertEqual(r.status_code, 201)

    def test_validation(self):
        for body in ({"signups_enabled": "yes"}, {"signups_enabled": 1}, {"default_plan_code": "nonsense"}, {"default_plan_code": 5}, {"colour": "red"}, {}, {"signups_enabled": False, "colour": "red"}):
            with self.subTest(body=body):
                self.patch("platform-settings", expect=400, body=body)
        self.assertTrue(sysconfig.get("signups_enabled"))  # a bad batch changes nothing
        Plan.objects.filter(code="pro").update(is_active=False)
        self.patch("platform-settings", expect=400, body={"default_plan_code": "pro"})

    def test_changes_are_recorded_only_when_something_changed(self):
        self.patch("platform-settings", body={"signups_enabled": True})
        self.assertEqual(self.audit("Changed setting").count(), 0)
        self.patch("platform-settings", body={"signups_enabled": False})
        log = PlatformLog.objects.get(message="Changed setting signups_enabled")
        self.assertEqual((log.context["old"], log.context["new"], log.context["admin_email"]), (True, False, "root@platform.com"))
        self.assertEqual(log.context["admin"], str(self.admin_user.pk))
        self.assertEqual(SystemSetting.objects.get(key="signups_enabled").updated_by, self.admin_user)
        self.assertIsNotNone({r["key"]: r for r in self.get("platform-settings")["settings"]}["signups_enabled"]["updated_at"])


class WatchingTests(PlatformTestCase):
    def test_overview_counts_and_daily_series(self):
        aid = self.alpha_agent()
        baid = self.beta_agent()
        for ago in (0, 0, 2):
            self.conv(self.org_a, aid, ago=ago, channel="voice" if ago == 2 else "widget")
        self.conv(self.beta, baid, ago=40)
        Organization.objects.filter(pk=self.beta.pk).update(is_active=False)
        AgentLog.objects.create(organization=self.org_a, agent_id=aid, level="error", event="llm_failed", detail={"message": "boom"})
        PlatformLog.objects.create(level="error", source="knowledge.index_source", message="indexing broke")
        d = self.get("platform-overview")
        self.assertEqual(d["users"], {"total": 3, "active": 3, "suspended": 0})
        self.assertEqual(d["organizations"], {"total": 2, "suspended": 1})
        self.assertEqual((d["agents"]["total"], d["agents"]["by_status"]["draft"]), (2, 2))
        self.assertEqual(d["conversations"], {"total": 4, "in_period": 3, "calls_in_period": 1})
        self.assertEqual(d["errors_last_24h"], {"agent_errors": 1, "platform_errors": 1})
        self.assertEqual(len(d["daily"]), 7)
        self.assertEqual(sum(x["conversations"] for x in d["daily"]), 3)
        self.assertEqual(sum(x["new_users"] for x in d["daily"]), 3)
        self.assertEqual(self.get("platform-overview", range="90d")["conversations"]["in_period"], 4)

    def test_usage_per_organization_most_tokens_first(self):
        aid = self.alpha_agent()
        baid = self.beta_agent()
        for org, agent, tokens in ((self.org_a, aid, (10, 5)), (self.beta, baid, (100, 100))):
            c = self.conv(org, agent)
            Message.objects.create(organization=org, conversation=c, role="assistant", content="x", prompt_tokens=tokens[0], completion_tokens=tokens[1])
        quiet = Organization.objects.create(name="Quiet")
        old = self.conv(self.org_a, aid, ago=60)
        Message.objects.create(organization=self.org_a, conversation=old, role="assistant", content="x", prompt_tokens=999, completion_tokens=1)
        Message.objects.filter(conversation=old).update(created_at=timezone.now() - timedelta(days=60))
        Lead.objects.create(organization=self.org_a, agent_id=aid, name="L", email="l@x.com")
        d = self.get("platform-usage")
        self.assertEqual([r["organization"]["name"] for r in d["results"]], ["Beta", "Alpha"])  # Quiet had no activity
        self.assertNotIn(str(quiet.pk), str(d))
        a = d["results"][1]
        self.assertEqual((a["tokens"], a["ai_replies"], a["conversations"], a["leads"]), (15, 1, 1, 1))
        self.assertEqual(len(self.get("platform-usage", limit=1)["results"]), 1)
        wide = self.get("platform-usage", range="90d")["results"]
        self.assertEqual([(r["organization"]["name"], r["tokens"]) for r in wide], [("Alpha", 1015), ("Beta", 200)])
        self.get("platform-usage", expect=400, limit=0)

    def test_logs_and_agent_logs_with_filters(self):
        aid = self.alpha_agent()
        PlatformLog.objects.create(level="error", source="knowledge.index_source", message="indexing broke", organization=self.org_a)
        PlatformLog.objects.create(level="info", source="other", message="fine")
        AgentLog.objects.create(organization=self.org_a, agent_id=aid, level="error", event="llm_failed", detail={})
        AgentLog.objects.create(organization=self.beta, agent_id=self.beta_agent(), level="info", event="answered", detail={})
        self.assertEqual(self.get("platform-log-list", level="error")["count"], 1)
        self.assertEqual(self.get("platform-log-list", source="other")["count"], 1)
        self.assertEqual(self.get("platform-log-list", search="broke")["count"], 1)
        self.assertEqual(self.get("platform-log-list", organization=str(self.org_a.pk))["count"], 1)
        older = PlatformLog.objects.create(level="info", source="older", message="older")
        PlatformLog.objects.filter(pk=older.pk).update(created_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.get("platform-log-list")["results"][-1]["source"], "older")  # newest first
        self.assertEqual(self.get("platform-agent-log-list", level="error")["count"], 1)
        self.assertEqual(self.get("platform-agent-log-list", organization=str(self.beta.pk))["results"][0]["event"], "answered")
        self.assertEqual(self.get("platform-agent-log-list", event="llm_failed")["results"][0]["agent_name"], "Alpha bot")
        self.get("platform-log-list", expect=400, level="loud")

    def test_error_summary_groups_and_ranks(self):
        aid = self.alpha_agent()
        for _ in range(3):
            AgentLog.objects.create(organization=self.org_a, agent_id=aid, level="error", event="llm_failed", detail={"message": "provider down"})
        AgentLog.objects.create(organization=self.org_a, agent_id=aid, level="info", event="answered", detail={})
        old = AgentLog.objects.create(organization=self.org_a, agent_id=aid, level="error", event="embedding_failed", detail={})
        AgentLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=30))
        for _ in range(5):
            PlatformLog.objects.create(level="error", source="knowledge.index_source", message="indexing broke")
        d = self.get("platform-errors")
        self.assertEqual([(e["kind"], e["name"], e["count"]) for e in d["results"]], [("platform", "knowledge.index_source", 5), ("agent", "llm_failed", 3)])
        self.assertEqual((d["total"], d["results"][1]["example"], d["results"][1]["organizations"], d["results"][0]["example"]), (8, "provider down", 1, "indexing broke"))
        self.assertEqual(self.get("platform-errors", range="90d")["total"], 9)
