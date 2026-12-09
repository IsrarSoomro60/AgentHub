"""Phase 10D-4: retention, deleting accounts and organizations, login lockout, email allowances."""
from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts import lockout
from apps.accounts.models import Membership, Organization, User
from apps.accounts.tests import PASSWORD, BaseAPITestCase, auth, register
from apps.agents.models import Agent
from apps.conversations.models import AgentLog, Conversation, Lead, Message
from apps.core import retention
from apps.core.models import PlatformLog
from apps.websites.models import Website


def seed(org, days_old=0, tag="x"):
    site = Website.objects.filter(organization=org).first() or Website.objects.create(organization=org, name="Site", url="https://s.example.com")
    agent = Agent.objects.filter(organization=org).first() or Agent.objects.create(organization=org, website=site, name="Bot")
    conv = Conversation.objects.create(organization=org, agent=agent, visitor_name=tag)
    Conversation.objects.filter(pk=conv.pk).update(started_at=timezone.now() - timedelta(days=days_old))
    Message.objects.create(organization=org, conversation=conv, role="user", content=f"hello {tag}")
    log = AgentLog.objects.create(organization=org, agent=agent, conversation=conv, event=f"e-{tag}")
    AgentLog.objects.filter(pk=log.pk).update(created_at=timezone.now() - timedelta(days=days_old))
    return conv, log, agent


class RetentionTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.data = register(self.client).data
        self.org = Organization.objects.get(id=self.data["organizations"][0]["organization"]["id"])
        self.other = register(self.client, "o@o.com", "Other").data
        self.other_org = Organization.objects.get(id=self.other["organizations"][0]["organization"]["id"])

    def set_days(self, org, value):
        org.config = {"retention_days": value}
        org.save()

    def test_old_chats_and_logs_go_new_ones_stay_and_leads_survive(self):
        old, old_log, agent = seed(self.org, 40, "old")
        new, new_log, _ = seed(self.org, 5, "new")
        lead = Lead.objects.create(organization=self.org, agent=agent, conversation=old, name="Kept")
        self.set_days(self.org, 30)
        done = retention.purge_old_data()
        self.assertEqual(done["conversations"], 1)
        self.assertFalse(Conversation.objects.filter(pk=old.pk).exists())
        self.assertFalse(Message.objects.filter(conversation_id=old.pk).exists())
        self.assertTrue(Conversation.objects.filter(pk=new.pk).exists())
        self.assertTrue(Message.objects.filter(conversation=new).exists())
        self.assertFalse(AgentLog.objects.filter(pk=old_log.pk).exists())
        self.assertTrue(AgentLog.objects.filter(pk=new_log.pk).exists())
        lead.refresh_from_db()
        self.assertEqual((lead.name, lead.conversation_id), ("Kept", None))

    def test_only_the_organization_that_asked_is_touched(self):
        mine, _, _ = seed(self.org, 400, "mine")
        theirs, _, _ = seed(self.other_org, 400, "theirs")
        self.set_days(self.org, 30)
        retention.purge_old_data()
        self.assertFalse(Conversation.objects.filter(pk=mine.pk).exists())
        self.assertTrue(Conversation.objects.filter(pk=theirs.pk).exists())

    def test_no_setting_or_a_bad_setting_keeps_everything(self):
        keep, _, _ = seed(self.org, 5000, "keep")
        for value in (None, 0, 3, 99999, True, "30", 12.5):
            with self.subTest(value=value):
                self.set_days(self.org, value)
                retention.purge_old_data()
                self.assertTrue(Conversation.objects.filter(pk=keep.pk).exists())
        self.org.config = {}
        self.org.save()
        retention.purge_old_data()
        self.assertTrue(Conversation.objects.filter(pk=keep.pk).exists())

    def test_the_edges_of_the_allowed_range_work(self):
        for days in (7, 3650):
            self.assertEqual(retention.retention_days(Organization(config={"retention_days": days})), days)
        for days in (6, 3651):
            self.assertIsNone(retention.retention_days(Organization(config={"retention_days": days})))

    @override_settings(AGENT_LOG_RETENTION_DAYS=90, PLATFORM_LOG_RETENTION_DAYS=180)
    def test_platform_wide_log_limits(self):
        _, old_log, _ = seed(self.org, 100, "o")
        _, fresh_log, _ = seed(self.org, 10, "f")
        old = PlatformLog.objects.create(message="old")
        PlatformLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=200))
        fresh = PlatformLog.objects.create(message="fresh")
        retention.purge_old_data()
        self.assertFalse(AgentLog.objects.filter(pk=old_log.pk).exists())
        self.assertTrue(AgentLog.objects.filter(pk=fresh_log.pk).exists())
        self.assertFalse(PlatformLog.objects.filter(pk=old.pk).exists())
        self.assertTrue(PlatformLog.objects.filter(pk=fresh.pk).exists())

    @override_settings(AGENT_LOG_RETENTION_DAYS=0, PLATFORM_LOG_RETENTION_DAYS=0)
    def test_zero_means_keep_logs_forever(self):
        _, log, _ = seed(self.org, 5000, "z")
        old = PlatformLog.objects.create(message="old")
        PlatformLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=5000))
        retention.purge_old_data()
        self.assertTrue(AgentLog.objects.filter(pk=log.pk).exists())
        self.assertTrue(PlatformLog.objects.filter(pk=old.pk).exists())

    def test_expired_sign_in_tokens_are_flushed(self):
        from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

        token = OutstandingToken.objects.first()
        OutstandingToken.objects.filter(pk=token.pk).update(expires_at=timezone.now() - timedelta(days=1))
        retention.purge_old_data()
        self.assertFalse(OutstandingToken.objects.filter(pk=token.pk).exists())

    def test_the_command_and_the_task_run_it(self):
        old, _, _ = seed(self.org, 400, "cmd")
        self.set_days(self.org, 30)
        out = StringIO()
        call_command("purge_old_data", stdout=out)
        self.assertIn("1 conversations", out.getvalue())
        old2, _, _ = seed(self.org, 400, "task")
        from apps.core.tasks import purge_old_data_task

        self.assertEqual(purge_old_data_task()["conversations"], 1)

    def test_the_setting_is_validated_when_saved_through_the_api(self):
        auth(self.client, self.data["tokens"])
        for bad in (3, 5000, "x", True, 1.5):
            r = self.client.patch(reverse("organization"), {"config": {"retention_days": bad}}, format="json")
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn("retention_days", r.json()["config"])
        self.assertEqual(self.client.patch(reverse("organization"), {"config": "text"}, format="json").status_code, 400)
        ok = self.client.patch(reverse("organization"), {"config": {"retention_days": 30}}, format="json")
        self.assertEqual((ok.status_code, ok.json()["config"]["retention_days"]), (200, 30))
        self.assertEqual(self.client.patch(reverse("organization"), {"config": {"retention_days": None}}, format="json").status_code, 200)


class DeleteAccountTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.data = register(self.client).data
        self.user = User.objects.get(email="owner@a.com")
        self.org = Organization.objects.get(id=self.data["organizations"][0]["organization"]["id"])
        auth(self.client, self.data["tokens"])

    def delete(self, password=PASSWORD):
        return self.client.delete(reverse("me"), {"password": password}, format="json")

    def test_wrong_or_missing_password_deletes_nothing(self):
        self.assertEqual(self.delete("wrong").status_code, 400)
        self.assertEqual(self.client.delete(reverse("me")).status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_a_sole_member_is_deleted_with_their_organization_and_its_data(self):
        conv, _, agent = seed(self.org, 0, "mine")
        self.assertEqual(self.delete().status_code, 204)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(Organization.objects.filter(pk=self.org.pk).exists())
        self.assertFalse(Conversation.objects.filter(pk=conv.pk).exists())
        self.assertFalse(Agent.objects.filter(pk=agent.pk).exists())
        self.assertTrue(PlatformLog.objects.filter(source="account_deletion", message="account deleted").exists())

    def test_the_log_line_names_no_email_and_no_chat_text(self):
        seed(self.org, 0, "secret-visitor")
        self.delete()
        text = " ".join(f"{p.message} {p.context}" for p in PlatformLog.objects.filter(source="account_deletion"))
        self.assertNotIn("owner@a.com", text)
        self.assertNotIn("secret-visitor", text)

    def test_the_deleted_person_cannot_sign_in_again(self):
        self.delete()
        self.client.credentials()
        self.assertEqual(self.client.post(reverse("login"), {"email": "owner@a.com", "password": PASSWORD}, format="json").status_code, 401)
        auth(self.client, self.data["tokens"])
        self.assertEqual(self.client.get(reverse("me")).status_code, 401)

    def test_a_sole_owner_with_other_members_must_hand_over_first(self):
        teammate = User.objects.create_user(email="t@a.com", password=PASSWORD)
        Membership.objects.create(user=teammate, organization=self.org, role=Membership.Role.ADMIN)
        r = self.delete()
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["organizations"], [self.org.name])
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertTrue(Organization.objects.filter(pk=self.org.pk).exists())

    def test_with_another_owner_the_organization_lives_on(self):
        teammate = User.objects.create_user(email="t@a.com", password=PASSWORD)
        Membership.objects.create(user=teammate, organization=self.org, role=Membership.Role.OWNER)
        seed(self.org, 0, "stay")
        self.assertEqual(self.delete().status_code, 204)
        self.assertTrue(Organization.objects.filter(pk=self.org.pk).exists())
        self.assertEqual(Membership.objects.filter(organization=self.org).count(), 1)
        self.assertEqual(Conversation.objects.filter(organization=self.org).count(), 1)

    def test_a_plain_member_just_leaves(self):
        member = User.objects.create_user(email="m@a.com", password=PASSWORD)
        Membership.objects.create(user=member, organization=self.org, role=Membership.Role.MEMBER)
        self.client.credentials()
        tokens = self.client.post(reverse("login"), {"email": "m@a.com", "password": PASSWORD}, format="json").json()["tokens"]
        auth(self.client, tokens)
        self.assertEqual(self.delete().status_code, 204)
        self.assertTrue(Organization.objects.filter(pk=self.org.pk).exists())

    def test_platform_admins_cannot_delete_themselves(self):
        self.user.is_superuser = True
        self.user.save()
        self.assertEqual(self.delete().status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_nobody_else_is_affected(self):
        other = register(self.client, "o@o.com", "Other").data
        auth(self.client, self.data["tokens"])
        self.delete()
        self.assertTrue(User.objects.filter(email="o@o.com").exists())
        self.assertTrue(Organization.objects.filter(name="Other").exists())
        self.assertIsNotNone(other)


class DeleteOrganizationTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.data = register(self.client).data
        self.org = Organization.objects.get(id=self.data["organizations"][0]["organization"]["id"])
        self.user = User.objects.get(email="owner@a.com")
        auth(self.client, self.data["tokens"])

    def delete(self, password=PASSWORD):
        return self.client.delete(reverse("organization"), {"password": password}, format="json")

    def login_as(self, email, role):
        member = User.objects.create_user(email=email, password=PASSWORD)
        Membership.objects.create(user=member, organization=self.org, role=role)
        self.client.credentials()
        tokens = self.client.post(reverse("login"), {"email": email, "password": PASSWORD}, format="json").json()["tokens"]
        auth(self.client, tokens)

    def test_owner_with_password_removes_everything(self):
        conv, _, agent = seed(self.org, 0, "gone")
        self.assertEqual(self.delete().status_code, 204)
        self.assertFalse(Organization.objects.filter(pk=self.org.pk).exists())
        self.assertFalse(Conversation.objects.filter(pk=conv.pk).exists())
        self.assertFalse(Website.objects.filter(pk=agent.website_id).exists())
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        log = PlatformLog.objects.get(source="account_deletion", message="organization deleted")
        self.assertEqual(log.context["name"], self.org.name)

    def test_wrong_password_deletes_nothing(self):
        self.assertEqual(self.delete("nope").status_code, 400)
        self.assertTrue(Organization.objects.filter(pk=self.org.pk).exists())

    def test_admins_and_members_cannot(self):
        for role in (Membership.Role.ADMIN, Membership.Role.MEMBER, Membership.Role.VIEWER):
            with self.subTest(role=role):
                self.login_as(f"{role}@a.com", role)
                self.assertEqual(self.delete().status_code, 403)
        self.assertTrue(Organization.objects.filter(pk=self.org.pk).exists())

    def test_an_api_key_cannot(self):
        from apps.accounts.models import APIKey

        _, raw = APIKey.generate(self.org, "all", ["*"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertIn(self.delete().status_code, (401, 403))
        self.assertTrue(Organization.objects.filter(pk=self.org.pk).exists())

    def test_someone_elses_organization_is_out_of_reach(self):
        other = register(self.client, "o@o.com", "Other").data
        auth(self.client, other["tokens"])
        self.assertEqual(self.delete(PASSWORD).status_code, 204)
        self.assertTrue(Organization.objects.filter(pk=self.org.pk).exists())


@override_settings(LOGIN_MAX_FAILURES=3, LOGIN_LOCK_SECONDS=900, LOGIN_MAX_FAILURES_PER_EMAIL=5, LOGIN_EMAIL_WINDOW_SECONDS=3600)
class LoginLockoutTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        register(self.client)
        self.client.credentials()

    def login(self, password="wrong-pass-123", email="owner@a.com", ip="1.1.1.1"):
        return self.client.post(reverse("login"), {"email": email, "password": password}, format="json", REMOTE_ADDR=ip)

    def throttle_free(self):
        return override_settings(REST_FRAMEWORK={**__import__("django.conf").conf.settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {**__import__("django.conf").conf.settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "auth": "1000/min"}})

    def test_wrong_passwords_are_401_until_the_limit_then_429_with_retry_after(self):
        with self.throttle_free():
            self.assertEqual([self.login().status_code for _ in range(3)], [401, 401, 401])
            r = self.login()
            self.assertEqual(r.status_code, 429)
            self.assertEqual(r["Retry-After"], "900")

    def test_the_right_password_is_also_refused_while_locked(self):
        with self.throttle_free():
            for _ in range(3):
                self.login()
            self.assertEqual(self.login(PASSWORD).status_code, 429)

    def test_a_success_clears_the_count_for_that_address(self):
        with self.throttle_free():
            self.login()
            self.login()
            self.assertEqual(self.login(PASSWORD).status_code, 200)
            self.assertEqual([self.login().status_code for _ in range(3)], [401, 401, 401])

    def test_another_address_is_not_locked_out_by_the_first(self):
        with self.throttle_free():
            for _ in range(3):
                self.login(ip="1.1.1.1")
            self.assertEqual(self.login(ip="1.1.1.1").status_code, 429)
            self.assertEqual(self.login(PASSWORD, ip="2.2.2.2").status_code, 200)

    def test_another_email_is_not_affected(self):
        register(self.client, "b@b.com", "Beta")
        self.client.credentials()
        with self.throttle_free():
            for _ in range(3):
                self.login()
            self.assertEqual(self.login(PASSWORD, email="b@b.com").status_code, 200)

    def test_spreading_guesses_over_many_addresses_still_locks_the_email(self):
        with self.throttle_free():
            for i in range(5):
                self.assertEqual(self.login(ip=f"9.9.9.{i}").status_code, 401)
            r = self.login(PASSWORD, ip="8.8.8.8")
            self.assertEqual(r.status_code, 429)

    def test_email_case_and_spaces_do_not_dodge_the_lock(self):
        with self.throttle_free():
            for variant in ("OWNER@a.com", " owner@A.com", "Owner@a.com "):
                self.login(email=variant)
            self.assertEqual(self.login(email="owner@a.com").status_code, 429)

    def test_unknown_emails_are_counted_too_and_answers_do_not_reveal_which_exist(self):
        with self.throttle_free():
            known = self.login().json()
            unknown = self.login(email="nobody@x.com").json()
            self.assertEqual(known, unknown)
            for _ in range(2):
                self.login(email="nobody@x.com")
            self.assertEqual(self.login(email="nobody@x.com").status_code, 429)

    def test_odd_bodies_do_not_crash_it(self):
        with self.throttle_free():
            for body in ({}, {"email": None}, {"email": ["a"]}, {"email": "x" * 5000, "password": "p"}):
                self.assertIn(self.client.post(reverse("login"), body, format="json").status_code, (400, 401))
            self.assertEqual(self.client.post(reverse("login"), [1, 2], format="json").status_code, 400)

    def test_cache_keys_hold_no_raw_email(self):
        self.login()
        keys = list(getattr(cache, "_cache", {}).keys())
        self.assertTrue(keys)
        self.assertFalse(any("owner@a.com" in str(k) for k in keys))


class EmailAllowanceTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.data = register(self.client).data
        self.client.credentials()
        mail.outbox.clear()

    @override_settings(EMAILS_PER_ADDRESS_PER_HOUR=2)
    def test_password_reset_mails_stop_after_the_allowance_but_the_answer_never_changes(self):
        answers = []
        for _ in range(4):
            cache.delete_many([k for k in getattr(cache, "_cache", {}) if str(k).endswith(":ratelimit")])
            r = self.client.post(reverse("forgot-password"), {"email": "owner@a.com"}, format="json", REMOTE_ADDR=f"7.7.7.{len(answers)}")
            answers.append((r.status_code, r.json()))
        self.assertEqual(len({str(a) for a in answers}), 1)
        self.assertEqual(len(mail.outbox), 2)

    @override_settings(EMAILS_PER_ADDRESS_PER_HOUR=2)
    def test_unknown_addresses_get_the_same_answer(self):
        r = self.client.post(reverse("forgot-password"), {"email": "nobody@x.com"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(EMAILS_PER_ADDRESS_PER_HOUR=2)
    def test_verification_resend_is_limited_per_account(self):
        auth(self.client, self.data["tokens"])
        codes = [self.client.post(reverse("resend-verification")).status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 429, 429])

    def test_a_new_window_starts_fresh(self):
        self.assertTrue(lockout.allow_email_action("x", "a@a.com", limit=1, window=1))
        self.assertFalse(lockout.allow_email_action("x", "a@a.com", limit=1, window=1))
        cache.clear()
        self.assertTrue(lockout.allow_email_action("x", "a@a.com", limit=1, window=1))


@override_settings(LOGIN_MAX_FAILURES=3)
class ForgedAddressTests(BaseAPITestCase):
    """With NUM_PROXIES set, a visitor cannot dodge the lock by inventing X-Forwarded-For entries."""

    def setUp(self):
        super().setUp()
        register(self.client)
        self.client.credentials()

    def attempt(self, forged, real="10.0.0.1"):
        return self.client.post(
            reverse("login"), {"email": "owner@a.com", "password": "wrong-pass-123"}, format="json",
            HTTP_X_FORWARDED_FOR=f"{forged}, {real}", REMOTE_ADDR="172.18.0.2",
        ).status_code  # fmt: skip

    def run_attempts(self):
        from django.conf import settings as dj

        rates = {**dj.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "auth": "1000/min"}
        return override_settings(REST_FRAMEWORK={**dj.REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": rates})

    def test_a_forged_first_entry_does_not_help_when_one_proxy_is_declared(self):
        from django.conf import settings as dj

        with override_settings(REST_FRAMEWORK={**dj.REST_FRAMEWORK, "NUM_PROXIES": 1, "DEFAULT_THROTTLE_RATES": {**dj.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "auth": "1000/min"}}):
            self.assertEqual([self.attempt(f"6.6.6.{i}") for i in range(4)], [401, 401, 401, 429])
            self.assertEqual(self.attempt("6.6.6.99", real="10.0.0.2"), 401)  # a genuinely different address is not locked


# --------------------------------------------------------------------------- email really goes out over SMTP
import socketserver  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
from pathlib import Path  # noqa: E402

from django.core.mail import send_mail  # noqa: E402
from django.test import SimpleTestCase  # noqa: E402


class _TinySmtp(socketserver.StreamRequestHandler):
    """Just enough SMTP (no TLS, no auth) to receive one message."""

    def handle(self):
        write = lambda text: self.wfile.write((text + "\r\n").encode())  # noqa: E731
        write("220 test ready")
        data_mode, body = False, []
        for raw in self.rfile:
            line = raw.decode().rstrip("\r\n")
            if data_mode:
                if line == ".":
                    data_mode = False
                    self.server.received.append("\n".join(body))
                    write("250 queued")
                else:
                    body.append(line)
                continue
            cmd = line.upper()
            if cmd.startswith("EHLO") or cmd.startswith("HELO"):
                write("250 hello")
            elif cmd.startswith("DATA"):
                data_mode = True
                write("354 go on")
            elif cmd.startswith("QUIT"):
                write("221 bye")
                return
            else:
                write("250 ok")


class SmtpSettingsTests(SimpleTestCase):
    def test_a_message_really_travels_over_smtp_with_the_configured_server(self):
        server = socketserver.TCPServer(("127.0.0.1", 0), _TinySmtp)
        server.received = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with override_settings(
                EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", EMAIL_HOST="127.0.0.1",
                EMAIL_PORT=server.server_address[1], EMAIL_USE_TLS=False, EMAIL_USE_SSL=False, EMAIL_HOST_USER="", EMAIL_HOST_PASSWORD="", EMAIL_TIMEOUT=5,
            ):  # fmt: skip
                send_mail("Verify your email", "Click the link", "hello@mycompany.org", ["person@example.com"])
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(len(server.received), 1)
        self.assertIn("Subject: Verify your email", server.received[0])
        self.assertIn("Click the link", server.received[0])

    def test_the_smtp_settings_come_from_the_environment(self):
        env = {
            "PATH": "/usr/bin:/usr/local/bin", "DJANGO_SETTINGS_MODULE": "config.settings",
            "EMAIL_HOST": "smtp.mail.example", "EMAIL_PORT": "2525", "EMAIL_HOST_USER": "u", "EMAIL_HOST_PASSWORD": "p",
            "EMAIL_USE_TLS": "False", "EMAIL_USE_SSL": "True", "EMAIL_TIMEOUT": "3",
        }  # fmt: skip
        code = "from django.conf import settings as s; print(s.EMAIL_HOST, s.EMAIL_PORT, s.EMAIL_HOST_USER, s.EMAIL_HOST_PASSWORD, s.EMAIL_USE_TLS, s.EMAIL_USE_SSL, s.EMAIL_TIMEOUT)"
        out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2], env=env, capture_output=True, text=True)
        self.assertEqual(out.stdout.split(), ["smtp.mail.example", "2525", "u", "p", "False", "True", "3"], out.stderr)

    def test_the_defaults_are_a_tls_submission_port_with_a_timeout(self):
        env = {"PATH": "/usr/bin:/usr/local/bin", "DJANGO_SETTINGS_MODULE": "config.settings"}
        code = "from django.conf import settings as s; print(s.EMAIL_PORT, s.EMAIL_USE_TLS, s.EMAIL_USE_SSL, s.EMAIL_TIMEOUT)"
        out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2], env=env, capture_output=True, text=True)
        self.assertEqual(out.stdout.split(), ["587", "True", "False", "10"], out.stderr)


class BrokenMailServerTests(BaseAPITestCase):
    """A mail server that is down must not break signup, leak which emails exist, or lose the account."""

    def broken(self):
        return override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", EMAIL_HOST="mail.invalid", EMAIL_TIMEOUT=1)

    def test_registration_still_succeeds_and_the_log_names_no_address(self):
        with self.broken(), self.assertLogs("apps.accounts.emails", level="ERROR") as captured:
            r = register(self.client, "new@a.com", "Alpha")
        self.assertEqual(r.status_code, 201)
        self.assertTrue(User.objects.filter(email="new@a.com").exists())
        self.assertNotIn("new@a.com", "\n".join(captured.output).replace("mail.invalid", ""))
        self.assertIn("verification", captured.output[0])

    def test_forgot_password_gives_the_same_answer_for_known_and_unknown_when_mail_is_down(self):
        register(self.client, "known@a.com", "Alpha")
        self.client.credentials()
        with self.broken(), self.assertLogs("apps.accounts.emails", level="ERROR"):
            known = self.client.post(reverse("forgot-password"), {"email": "known@a.com"}, format="json")
        unknown = self.client.post(reverse("forgot-password"), {"email": "nobody@a.com"}, format="json")
        self.assertEqual((known.status_code, known.json()), (unknown.status_code, unknown.json()))

    def test_asking_for_another_verification_email_says_so_honestly(self):
        data = register(self.client, "v@a.com", "Alpha").data
        auth(self.client, data["tokens"])
        with self.broken(), self.assertLogs("apps.accounts.emails", level="ERROR"):
            r = self.client.post(reverse("resend-verification"))
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("sent.", r.json()["detail"])


class BeatScheduleTests(SimpleTestCase):
    def test_every_scheduled_task_exists_and_the_housekeeping_jobs_are_all_scheduled(self):
        from django.conf import settings

        from config.celery import app

        app.loader.import_default_modules()
        scheduled = {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
        self.assertEqual(scheduled, {"conversations.close_stale", "voice.close_stale_calls", "core.purge_old_data"})
        for name in scheduled:
            self.assertIn(name, app.tasks, f"{name} is scheduled but not registered")
        for entry in settings.CELERY_BEAT_SCHEDULE.values():
            self.assertGreaterEqual(entry["schedule"], 60)


class ProxyCountWiringTests(SimpleTestCase):
    def read(self, **extra):
        env = {"PATH": "/usr/bin:/usr/local/bin", "DJANGO_SETTINGS_MODULE": "config.settings", **extra}
        code = "from django.conf import settings as s; print(s.NUM_PROXIES, s.REST_FRAMEWORK['NUM_PROXIES'])"
        out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2], env=env, capture_output=True, text=True)
        return out.stdout.split(), out.stderr

    def test_the_number_reaches_the_rest_framework_settings(self):
        self.assertEqual(self.read(NUM_PROXIES="2")[0], ["2", "2"])
        self.assertEqual(self.read(NUM_PROXIES="0")[0], ["0", "0"])
        self.assertEqual(self.read(NUM_PROXIES="")[0], ["None", "None"])
        self.assertEqual(self.read()[0], ["None", "None"])
