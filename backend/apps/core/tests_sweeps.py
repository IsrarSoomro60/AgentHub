"""Phase 10D-3: sweeps that fail when a NEW route is added without a deliberate permission or isolation story.

1. Permission inventory: every /api/v1/ route is classified by what protects it. Public and
   login-only routes must be listed by name below; anything else must be tenant-role or platform-admin.
2. Cross-tenant sweep: organisation A owns one object of every tenant model; organisation B's owner
   calls every tenant route with every one of A's ids and must never get a success or see A's data.
"""
import re

from django.core.cache import cache
from django.urls import get_resolver, resolve
from rest_framework.permissions import AllowAny, IsAuthenticated

from apps.accounts.models import Organization
from apps.accounts.tests import BaseAPITestCase, auth, register
from apps.agents.models import Agent
from apps.conversations.models import AgentLog, Conversation, Lead, Message
from apps.core.tenancy import HasOrgRole, IsOrgAdmin
from apps.knowledge.models import Chunk, KnowledgeBase, KnowledgeSource
from apps.platformadmin.permissions import IsPlatformAdmin
from apps.websites.models import Website

# Views that anyone on the internet may call. Adding one means adding it here on purpose.
PUBLIC_VIEWS = {
    "health", "RegisterView", "LoginView", "TokenRefreshView", "VerifyEmailView", "ForgotPasswordView",
    "ResetPasswordView", "PublicConfigView", "PublicChatView", "PublicHistoryView", "PublicEndView",
    "PublicRatingView", "PublicLeadView",
}
# Views that need a login but are about the person, not an organisation.
LOGIN_ONLY_VIEWS = {
    "LogoutView", "ResendVerificationView", "ChangePasswordView", "MeView", "ProviderCatalogView", "APIRootView",
}
TENANT_PERMS = {HasOrgRole, IsOrgAdmin}


def _name(p):
    return p.__name__ if isinstance(p, type) else type(p).__name__


def routes():
    """Yield (path pattern, route name, view class or function, [permission classes])."""

    def walk(patterns, prefix=""):
        for p in patterns:
            if hasattr(p, "url_patterns"):
                yield from walk(p.url_patterns, prefix + str(p.pattern))
            else:
                cb = p.callback
                cls = getattr(cb, "cls", None) or getattr(cb, "view_class", None)
                perms = list(getattr(cls, "permission_classes", [])) if cls else []
                if not cls:  # function view decorated by @permission_classes
                    perms = list(getattr(getattr(cb, "cls", cb), "permission_classes", []) or getattr(cb, "permission_classes", []))
                yield (prefix + str(p.pattern)).replace("^", ""), p.name, (cls.__name__ if cls else cb.__name__), perms

    for row in walk(get_resolver().url_patterns):
        if row[0].startswith("api/v1/"):
            yield row


def perm_set(perms):
    out = set()
    for p in perms:
        out.add(p if isinstance(p, type) else type(p))
    return out


class PermissionInventoryTests(BaseAPITestCase):
    def test_there_are_routes_to_check(self):
        self.assertGreater(len(list(routes())), 100)

    def test_every_route_is_public_login_only_tenant_or_platform_on_purpose(self):
        problems = []
        for path, name, view, perms in routes():
            kinds = perm_set(perms)
            if kinds & {IsPlatformAdmin}:
                if not path.startswith("api/v1/platform/"):
                    problems.append(f"{view} {path}: platform permission outside /platform/")
            elif path.startswith("api/v1/platform/"):
                problems.append(f"{view} {path}: /platform/ route without IsPlatformAdmin")
            elif kinds & TENANT_PERMS:
                if kinds & {AllowAny}:
                    problems.append(f"{view} {path}: tenant route also allows anyone")
            elif AllowAny in kinds:
                if view not in PUBLIC_VIEWS:
                    problems.append(f"{view} {path}: open to anyone but not in PUBLIC_VIEWS")
            elif view in PUBLIC_VIEWS or not kinds or kinds == {IsAuthenticated}:
                if view not in PUBLIC_VIEWS | LOGIN_ONLY_VIEWS:
                    problems.append(f"{view} {path}: login-only but not in LOGIN_ONLY_VIEWS")
            else:
                problems.append(f"{view} {path}: unclassified permissions {sorted(_name(k) for k in kinds)}")
        self.assertEqual(problems, [])

    def test_public_views_are_only_under_known_prefixes(self):
        for path, name, view, perms in routes():
            if view in PUBLIC_VIEWS and view.startswith("Public"):
                self.assertTrue(path.startswith("api/v1/public/"), path)

    def test_the_allowlists_have_no_stale_names(self):
        seen = {view for _, _, view, _ in routes()}
        self.assertEqual(sorted((PUBLIC_VIEWS | LOGIN_ONLY_VIEWS) - seen), [])

    def test_every_organisation_scoped_view_really_filters_by_organisation(self):
        """A tenant viewset without TenantViewSetMixin would silently serve every organisation's rows."""
        from apps.core.tenancy import TenantViewSetMixin

        loose = []
        def walk(patterns):
            for p in patterns:
                if hasattr(p, "url_patterns"):
                    yield from walk(p.url_patterns)
                else:
                    yield p.callback

        for cb in walk(get_resolver().url_patterns):
            cls = getattr(cb, "cls", None) or getattr(cb, "view_class", None)
            if cls is None or not hasattr(cls, "queryset") and not hasattr(cls, "get_queryset"):
                continue
            kinds = perm_set(getattr(cls, "permission_classes", []))
            model = getattr(getattr(cls, "queryset", None), "model", None)
            if kinds & TENANT_PERMS and model is not None and hasattr(model, "organization") and not issubclass(cls, TenantViewSetMixin):
                loose.append(cls.__name__)
        self.assertEqual(sorted(set(loose)), [])


# --------------------------------------------------------------------------- cross-tenant sweep
def pattern_with(path, values):
    """Turn a URL pattern (path converters or DRF regex) into a URL, or None if it cannot be filled."""
    if "format" in path:  # the .json style duplicates
        return None
    url = re.sub(r"\(\?P<(\w+)>[^)]*\)", lambda m: values.get(m.group(1), "x"), path)
    url = re.sub(r"<(?:\w+:)?(\w+)>", lambda m: values.get(m.group(1), "x"), url)
    url = url.replace("^", "").replace("$", "").replace("\\", "")
    return "/" + url


class CrossTenantSweepTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        a = register(self.client, "a@a.com", "Alpha").data
        b = register(self.client, "b@b.com", "Beta").data
        self.a, self.b = a, b
        self.org_a = Organization.objects.get(id=a["organizations"][0]["organization"]["id"])
        o = self.org_a
        site = Website.objects.create(organization=o, name="ALPHA-SECRET-SITE", url="https://alpha.example.com")
        kb = KnowledgeBase.objects.create(organization=o, name="ALPHA-SECRET-KB", website=site)
        src = KnowledgeSource.objects.create(organization=o, knowledge_base=kb, source_type="text", title="ALPHA-SECRET-SRC", text_content="alpha only")
        chunk = Chunk.objects.create(organization=o, knowledge_base=kb, source=src, content="ALPHA-SECRET-CHUNK")
        agent = Agent.objects.create(organization=o, website=site, name="ALPHA-SECRET-AGENT")
        agent.knowledge_bases.add(kb)
        conv = Conversation.objects.create(organization=o, agent=agent, visitor_name="ALPHA-SECRET-VISITOR")
        msg = Message.objects.create(organization=o, conversation=conv, role="user", content="ALPHA-SECRET-MESSAGE")
        lead = Lead.objects.create(organization=o, agent=agent, conversation=conv, name="ALPHA-SECRET-LEAD", email="lead@alpha.example.com")
        log = AgentLog.objects.create(organization=o, agent=agent, conversation=conv, event="ALPHA-SECRET-EVENT")
        self.objects = [site, kb, src, chunk, agent, conv, msg, lead, log]
        self.ids = {str(x.pk) for x in self.objects} | {str(o.id), o.slug}
        self.secrets = ["ALPHA-SECRET", "lead@alpha.example.com", "a@a.com"]
        self.client.credentials()
        auth(self.client, b["tokens"])

    def tenant_routes(self):
        for path, name, view, perms in routes():
            if perm_set(perms) & TENANT_PERMS:
                yield path, view

    def assert_clean(self, r, label):
        self.assertLess(r.status_code if r.status_code >= 400 else 400, 500, f"{label} crashed: {r.status_code}")
        if r.status_code >= 500:
            self.fail(f"{label} crashed")
        text = r.content.decode("utf-8", "ignore")
        for s in self.secrets:
            self.assertNotIn(s, text, f"{label} leaked {s}")
        for i in self.ids:
            self.assertNotIn(i, text, f"{label} leaked id {i}")

    def test_the_sweep_covers_a_meaningful_number_of_routes(self):
        self.assertGreater(len(list(self.tenant_routes())), 50)
        self.assertEqual(len(self.objects), 9)

    def test_organisation_b_never_sees_or_changes_organisation_a(self):
        calls = 0
        for path, view in self.tenant_routes():
            has_params = bool(re.search(r"<|\(\?P", path.replace("(?P<format>", "")))
            candidates = [{}]
            if has_params:
                candidates = [{n: str(x.pk) for n in re.findall(r"<(?:\w+:)?(\w+)>|\(\?P<(\w+)>", path) for n in n if n} for x in self.objects]
            for values in candidates:
                url = pattern_with(path, values)
                if url is None:
                    continue
                for method in ("get", "patch", "delete", "post", "put"):
                    cache.clear()  # rate limits would hide the real answer
                    r = getattr(self.client, method)(url, {}, format="json")
                    self.assert_clean(r, f"{method.upper()} {url}")
                    if has_params and method in ("get", "patch", "delete", "put"):
                        self.assertIn(r.status_code, (403, 404, 405, 400), f"{method.upper()} {url} -> {r.status_code}")
                    calls += 1
        self.assertGreater(calls, 500)

    def test_naming_organisation_a_in_the_header_is_refused_everywhere(self):
        auth(self.client, self.b["tokens"], org=str(self.org_a.id))
        checked = 0
        for path, view in self.tenant_routes():
            url = pattern_with(path, {})
            if url is None or re.search(r"<|\(\?P", path.replace("(?P<format>", "")):
                continue
            r = self.client.get(url)
            self.assertIn(r.status_code, (403, 404, 405), f"GET {url} with A's header -> {r.status_code}")
            self.assert_clean(r, f"GET {url}")
            checked += 1
        self.assertGreater(checked, 15)

    def test_objects_are_still_intact_afterwards(self):
        self.test_organisation_b_never_sees_or_changes_organisation_a()
        for obj in self.objects:
            self.assertTrue(type(obj).objects.filter(pk=obj.pk).exists(), obj)
        self.assertEqual(Agent.objects.get(pk=self.objects[4].pk).name, "ALPHA-SECRET-AGENT")
