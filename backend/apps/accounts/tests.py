import re
from urllib.parse import unquote

from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APITestCase

from .models import Membership, Organization, User

PASSWORD = "Str0ng-Passw0rd!"


class BaseAPITestCase(APITestCase):
    def setUp(self):
        cache.clear()  # reset rate-limit counters between tests
        super().setUp()


def register(client, email="owner@a.com", org="Alpha Co"):
    return client.post(
        reverse("register"),
        {"email": email, "password": PASSWORD, "full_name": "Test User", "organization_name": org},
        format="json",
    )


def auth(client, tokens, org=None):
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}", **({"HTTP_X_ORGANIZATION": org} if org else {}))


class AuthFlowTests(BaseAPITestCase):
    def test_register_creates_user_org_and_owner_membership(self):
        r = register(self.client)
        self.assertEqual(r.status_code, 201)
        user = User.objects.get(email="owner@a.com")
        m = Membership.objects.get(user=user)
        self.assertEqual(m.role, Membership.Role.OWNER)
        self.assertEqual(m.organization.name, "Alpha Co")
        self.assertEqual(m.organization.plan.code, "free")
        self.assertFalse(user.email_verified)
        self.assertIn("access", r.data["tokens"])
        self.assertEqual(len(mail.outbox), 1)

    def test_register_rejects_duplicate_email_and_weak_password(self):
        register(self.client)
        self.assertEqual(register(self.client, email="OWNER@a.com").status_code, 400)
        r = self.client.post(
            reverse("register"),
            {"email": "x@a.com", "password": "123", "full_name": "X", "organization_name": "X"},
            format="json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("password", r.json())  # shown next to the password field, not as a general error
        self.assertNotIn("non_field_errors", r.json())

    def test_a_weak_new_password_on_reset_is_a_400_next_to_the_field_and_the_link_still_works(self):
        register(self.client)
        mail.outbox.clear()
        self.client.post(reverse("forgot-password"), {"email": "owner@a.com"}, format="json")
        uid, token = map(unquote, re.search(r"uid=([^&\s]+)&token=([^\s]+)", mail.outbox[0].body).groups())
        weak = self.client.post(reverse("reset-password"), {"uid": uid, "token": token, "new_password": "password"}, format="json")
        self.assertEqual(weak.status_code, 400)
        self.assertIn("new_password", weak.json())
        self.assertEqual(self.client.post(reverse("login"), {"email": "owner@a.com", "password": PASSWORD}, format="json").status_code, 200)  # unchanged
        strong = self.client.post(reverse("reset-password"), {"uid": uid, "token": token, "new_password": "An0ther-Str0ng-Pass!"}, format="json")
        self.assertEqual(strong.status_code, 200)  # the same link can still be used after a mistake

    def test_login_and_logout_blacklists_refresh(self):
        register(self.client)
        r = self.client.post(reverse("login"), {"email": "Owner@A.com", "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200)
        tokens = r.data["tokens"]
        auth(self.client, tokens)
        self.assertEqual(self.client.post(reverse("logout"), {"refresh": tokens["refresh"]}, format="json").status_code, 204)
        self.client.credentials()
        again = self.client.post(reverse("token-refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(again.status_code, 401)

    def test_logout_revokes_the_whole_refresh_chain(self):
        """Refreshing rotates the token; logging out must end the session, not just the last token."""
        register(self.client)
        login = self.client.post(reverse("login"), {"email": "owner@a.com", "password": PASSWORD}, format="json")
        first = login.data["tokens"]["refresh"]
        rotated = self.client.post(reverse("token-refresh"), {"refresh": first}, format="json")
        self.assertEqual(rotated.status_code, 200)
        second = rotated.data["refresh"]
        auth(self.client, login.data["tokens"])
        self.assertEqual(self.client.post(reverse("logout"), {"refresh": second}, format="json").status_code, 204)
        self.client.credentials()
        for old in (first, second):
            r = self.client.post(reverse("token-refresh"), {"refresh": old}, format="json")
            self.assertEqual(r.status_code, 401)

    def test_login_wrong_password(self):
        register(self.client)
        r = self.client.post(reverse("login"), {"email": "owner@a.com", "password": "nope"}, format="json")
        self.assertEqual(r.status_code, 401)

    def test_email_verification(self):
        r = register(self.client)
        token = unquote(re.search(r"token=([^\s&]+)", mail.outbox[0].body).group(1))
        self.assertEqual(self.client.post(reverse("verify-email"), {"token": "bad"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(reverse("verify-email"), {"token": token}, format="json").status_code, 200)
        self.assertTrue(User.objects.get(email="owner@a.com").email_verified)

    def test_forgot_and_reset_password(self):
        register(self.client)
        mail.outbox.clear()
        # unknown email gets the same answer and sends nothing
        r = self.client.post(reverse("forgot-password"), {"email": "ghost@a.com"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)
        self.client.post(reverse("forgot-password"), {"email": "owner@a.com"}, format="json")
        body = mail.outbox[0].body
        uid, token = map(unquote, re.search(r"uid=([^&\s]+)&token=([^\s]+)", body).groups())
        new = "An0ther-Str0ng-Pass!"
        ok = self.client.post(reverse("reset-password"), {"uid": uid, "token": token, "new_password": new}, format="json")
        self.assertEqual(ok.status_code, 200)
        # token is single-use: it stops working once the password changed
        reuse = self.client.post(reverse("reset-password"), {"uid": uid, "token": token, "new_password": new + "x"}, format="json")
        self.assertEqual(reuse.status_code, 400)
        login = self.client.post(reverse("login"), {"email": "owner@a.com", "password": new}, format="json")
        self.assertEqual(login.status_code, 200)

    def test_change_password_requires_current(self):
        tokens = register(self.client).data["tokens"]
        auth(self.client, tokens)
        bad = self.client.post(reverse("change-password"), {"current_password": "x", "new_password": "Zxcvbnm-12345"}, format="json")
        self.assertEqual(bad.status_code, 400)
        good = self.client.post(reverse("change-password"), {"current_password": PASSWORD, "new_password": "Zxcvbnm-12345"}, format="json")
        self.assertEqual(good.status_code, 200)

    def test_me_and_profile_update(self):
        tokens = register(self.client).data["tokens"]
        auth(self.client, tokens)
        self.assertEqual(self.client.get(reverse("me")).data["user"]["email"], "owner@a.com")
        r = self.client.patch(reverse("me"), {"full_name": "New Name", "email": "hacker@x.com"}, format="json")
        self.assertEqual(r.data["full_name"], "New Name")
        self.assertEqual(r.data["email"], "owner@a.com")  # email is read-only here

    def test_requires_authentication(self):
        for name in ("me", "organization"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 401)


class PlatformAdminFlagTests(BaseAPITestCase):
    """The dashboard needs to know whether to show the platform admin pages."""

    def _me(self, email, superuser):
        tokens = register(self.client, email=email, org=f"Org {email}").data["tokens"]
        User.objects.filter(email=email).update(is_superuser=superuser)
        auth(self.client, tokens)
        return self.client.get(reverse("me")).data["user"]

    def test_flag_is_true_only_for_platform_admins(self):
        self.assertIs(self._me("staff@a.com", True)["is_platform_admin"], True)
        self.assertIs(self._me("plain@a.com", False)["is_platform_admin"], False)

    def test_a_person_cannot_make_themselves_admin_through_their_profile(self):
        tokens = register(self.client, email="sneaky@a.com", org="Sneaky").data["tokens"]
        auth(self.client, tokens)
        self.client.patch(reverse("me"), {"is_platform_admin": True, "is_superuser": True}, format="json")
        self.assertFalse(User.objects.get(email="sneaky@a.com").is_superuser)


class TenantIsolationTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.a = register(self.client, "a@a.com", "Alpha").data
        self.b = register(self.client, "b@b.com", "Beta").data
        self.org_a = self.a["organizations"][0]["organization"]["id"]
        self.org_b = self.b["organizations"][0]["organization"]["id"]
        self.client.credentials()

    def test_user_cannot_use_another_organization(self):
        auth(self.client, self.a["tokens"], org=self.org_b)
        self.assertEqual(self.client.get(reverse("organization")).status_code, 403)
        self.assertEqual(self.client.get(reverse("member-list")).status_code, 403)

    def test_org_endpoint_returns_only_own_org(self):
        auth(self.client, self.a["tokens"])
        r = self.client.get(reverse("organization"))
        self.assertEqual(r.data["name"], "Alpha")
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.client.get(reverse("organization")).data["name"], "Beta")

    def test_member_list_is_scoped_and_cross_tenant_detail_404(self):
        auth(self.client, self.b["tokens"])
        member_b = self.client.get(reverse("member-list")).data["results"][0]["id"]
        auth(self.client, self.a["tokens"])
        listing = self.client.get(reverse("member-list")).data["results"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(listing[0]["user"]["email"], "a@a.com")
        self.assertEqual(self.client.get(reverse("member-detail", args=[member_b])).status_code, 404)
        self.assertEqual(self.client.delete(reverse("member-detail", args=[member_b])).status_code, 404)

    def test_multiple_orgs_require_header(self):
        user = User.objects.get(email="a@a.com")
        extra = Organization.objects.create(name="Second")
        Membership.objects.create(user=user, organization=extra, role=Membership.Role.MEMBER)
        auth(self.client, self.a["tokens"])
        self.assertEqual(self.client.get(reverse("organization")).status_code, 400)
        auth(self.client, self.a["tokens"], org=str(extra.id))
        self.assertEqual(self.client.get(reverse("organization")).data["name"], "Second")
        auth(self.client, self.a["tokens"], org=extra.slug)  # slug also accepted
        self.assertEqual(self.client.get(reverse("organization")).status_code, 200)

    def test_role_permissions(self):
        org = Organization.objects.get(id=self.org_a)
        viewer = User.objects.create_user("v@a.com", PASSWORD)
        Membership.objects.create(user=viewer, organization=org, role=Membership.Role.VIEWER)
        tokens = self.client.post(reverse("login"), {"email": "v@a.com", "password": PASSWORD}, format="json").data["tokens"]
        auth(self.client, tokens)
        self.assertEqual(self.client.get(reverse("organization")).status_code, 200)
        self.assertEqual(self.client.patch(reverse("organization"), {"name": "Hacked"}, format="json").status_code, 403)

    def test_owner_can_update_org_profile(self):
        auth(self.client, self.a["tokens"])
        r = self.client.patch(reverse("organization"), {"industry": "Retail", "slug": "hijack"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["industry"], "Retail")
        self.assertNotEqual(r.data["slug"], "hijack")

    def test_last_owner_cannot_be_removed_or_demoted(self):
        auth(self.client, self.a["tokens"])
        mid = self.client.get(reverse("member-list")).data["results"][0]["id"]
        self.assertEqual(self.client.patch(reverse("member-detail", args=[mid]), {"role": "member"}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(reverse("member-detail", args=[mid])).status_code, 403)

    def test_admin_cannot_touch_owner(self):
        org = Organization.objects.get(id=self.org_a)
        admin = User.objects.create_user("adm@a.com", PASSWORD)
        Membership.objects.create(user=admin, organization=org, role=Membership.Role.ADMIN)
        owner_mid = Membership.objects.get(user__email="a@a.com").id
        tokens = self.client.post(reverse("login"), {"email": "adm@a.com", "password": PASSWORD}, format="json").data["tokens"]
        auth(self.client, tokens)
        self.assertEqual(self.client.delete(reverse("member-detail", args=[owner_mid])).status_code, 403)
