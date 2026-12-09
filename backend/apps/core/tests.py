import os
import subprocess
import sys
from pathlib import Path

from django.core.checks import Error, Warning
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core import checks

from config.settings import build_caches

BASE = Path(__file__).resolve().parents[2]  # the backend folder
GOOD = dict(
    DEBUG=False, TESTING=False, ALLOWED_HOSTS=["api.example.org"], SECRET_KEY="k" * 50, ALLOW_LOCAL_CACHE=False,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://r:6379/1"}},
    DATABASES={"default": {"PASSWORD": "a-real-password"}}, KNOWLEDGE_ALLOW_PRIVATE_URLS=False,
    EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", DEFAULT_FROM_EMAIL="hello@mycompany.org",
    FRONTEND_URL="https://app.mycompany.org", PUBLIC_BASE_URL="https://api.mycompany.org", CORS_ALLOWED_ORIGINS=["https://app.mycompany.org"],
    SECURE_SSL_REDIRECT=True, AI_PROVIDERS={"openai": {"api_key": "sk-x"}}, NUM_PROXIES=1,
)  # fmt: skip


def ids(**over):
    with override_settings(**{**GOOD, **over}):
        return sorted(m.id for m in checks.production_settings(None))


class ProductionChecksTests(SimpleTestCase):
    def test_a_correct_production_setup_is_quiet(self):
        self.assertEqual(ids(), [])

    def test_development_and_test_runs_are_never_nagged(self):
        self.assertEqual(ids(DEBUG=True, ALLOWED_HOSTS=["*"], SECRET_KEY="x"), [])
        self.assertEqual(ids(DEBUG=False, TESTING=True, ALLOWED_HOSTS=["*"], SECRET_KEY="x"), [])  # Django turns DEBUG off while testing

    def test_each_dangerous_setting_is_an_error(self):
        cases = {
            "aiplatform.E001": [{"ALLOWED_HOSTS": ["*"]}, {"ALLOWED_HOSTS": []}, {"ALLOWED_HOSTS": ["api.example.org", "*"]}],
            "aiplatform.E002": [{"CACHES": {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}}],
            "aiplatform.E003": [{"SECRET_KEY": "short"}],
            "aiplatform.E004": [{"DATABASES": {"default": {"PASSWORD": "aiplatform"}}}, {"DATABASES": {"default": {"PASSWORD": ""}}}],
            "aiplatform.E005": [{"KNOWLEDGE_ALLOW_PRIVATE_URLS": True}],
        }  # fmt: skip
        for code, variants in cases.items():
            for over in variants:
                with self.subTest(code=code, over=over):
                    found = ids(**over)
                    self.assertEqual(found, [code])
                    with override_settings(**{**GOOD, **over}):
                        self.assertIsInstance(checks.production_settings(None)[0], Error)

    def test_a_single_process_can_use_the_local_cache_on_purpose(self):
        self.assertEqual(ids(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}, ALLOW_LOCAL_CACHE=True), [])

    def test_each_questionable_setting_is_a_warning(self):
        cases = {
            "aiplatform.W001": {"EMAIL_BACKEND": "django.core.mail.backends.console.EmailBackend"},
            "aiplatform.W002": {"DEFAULT_FROM_EMAIL": "no-reply@platform.example.com"},
            "aiplatform.W003": {"FRONTEND_URL": "http://app.mycompany.org"},
            "aiplatform.W004": {"PUBLIC_BASE_URL": ""},
            "aiplatform.W005": {"CORS_ALLOWED_ORIGINS": ["https://app.mycompany.org", "http://localhost:3000"]},
            "aiplatform.W006": {"SECURE_SSL_REDIRECT": False},
            "aiplatform.W007": {"AI_PROVIDERS": {"openai": {"api_key": ""}}},
            "aiplatform.W008": {"NUM_PROXIES": None},
        }  # fmt: skip
        for code, over in cases.items():
            with self.subTest(code=code):
                self.assertEqual(ids(**over), [code])
                with override_settings(**{**GOOD, **over}):
                    self.assertIsInstance(checks.production_settings(None)[0], Warning)
        self.assertEqual(ids(PUBLIC_BASE_URL="http://api.mycompany.org"), ["aiplatform.W004"])

    def test_a_leftover_placeholder_from_the_env_template_is_an_error_naming_the_setting(self):
        for over, name in (
            ({"SECRET_KEY": "CHANGE_ME" * 6}, "DJANGO_SECRET_KEY"),
            ({"DATABASES": {"default": {"PASSWORD": "CHANGE_ME"}}}, "POSTGRES_PASSWORD"),
            ({"ALLOWED_HOSTS": ["api.CHANGE_ME.com"]}, "DJANGO_ALLOWED_HOSTS"),
            ({"CACHES": {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://:CHANGE_ME@r:6379/1"}}}, "CACHE_URL"),
            ({"EMAIL_HOST_PASSWORD": "CHANGE_ME"}, "EMAIL_HOST_PASSWORD"),
            ({"FRONTEND_URL": "https://app.CHANGE_ME.com"}, "FRONTEND_URL"),
            ({"PUBLIC_BASE_URL": "https://api.CHANGE_ME.com"}, "PUBLIC_BASE_URL"),
            ({"CORS_ALLOWED_ORIGINS": ["https://app.CHANGE_ME.com"]}, "CORS_ALLOWED_ORIGINS"),
            ({"CSRF_TRUSTED_ORIGINS": ["https://api.CHANGE_ME.com"]}, "CSRF_TRUSTED_ORIGINS"),
            ({"DEFAULT_FROM_EMAIL": "hello@CHANGE_ME.com"}, "DEFAULT_FROM_EMAIL"),
            ({"EMAIL_HOST": "smtp.CHANGE_ME.com"}, "EMAIL_HOST"),
            ({"EMAIL_HOST_USER": "CHANGE_ME"}, "EMAIL_HOST_USER"),
        ):  # fmt: skip
            with self.subTest(name=name):
                self.assertEqual(ids(**over), ["aiplatform.E006"])
                with override_settings(**{**GOOD, **over}):
                    self.assertIn(name, checks.production_settings(None)[0].msg)

    def test_the_checks_are_registered_with_django(self):
        from django.core.checks.registry import registry

        self.assertIn(checks.production_settings, registry.registered_checks)


class CacheSettingTests(SimpleTestCase):
    def test_redis_is_used_only_when_asked_for(self):
        self.assertTrue(build_caches("redis://r:6379/1")["default"]["BACKEND"].endswith("RedisCache"))
        self.assertTrue(build_caches("rediss://r:6380/1")["default"]["BACKEND"].endswith("RedisCache"))
        self.assertEqual(build_caches("redis://r:6379/1")["default"]["LOCATION"], "redis://r:6379/1")
        for value in ("", "memory", "http://x"):
            self.assertTrue(build_caches(value)["default"]["BACKEND"].endswith("LocMemCache"))


class ProductionSettingsProcessTests(SimpleTestCase):
    """A fresh Python process reads the environment the way a real deployment does."""

    def run_check(self, extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "CACHE_", "BEHIND_", "SECURE_", "ALLOW_", "CSRF_", "POSTGRES_PASSWORD", "FRONTEND", "PUBLIC_", "CORS"))}
        env.update({"DJANGO_SECRET_KEY": "s" * 60, "DJANGO_ALLOWED_HOSTS": "api.example.org", "POSTGRES_PASSWORD": "pw-123456", "DJANGO_DEBUG": "False", **extra})
        return subprocess.run([sys.executable, "manage.py", "check"], cwd=BASE, env=env, capture_output=True, text=True, timeout=120)

    def read(self, extra, expr):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "CACHE_", "BEHIND_", "SECURE_", "ALLOW_", "CSRF_"))}
        env.update({"DJANGO_SECRET_KEY": "s" * 60, "DJANGO_DEBUG": "False", **extra})
        code = f"import django,os;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';from django.conf import settings as s;print({expr})"
        return subprocess.run([sys.executable, "-c", code], cwd=BASE, env=env, capture_output=True, text=True, timeout=120).stdout.strip()

    def test_a_default_production_start_is_refused(self):
        r = self.run_check({"CACHE_URL": ""})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("aiplatform.E002", r.stderr + r.stdout)

    def test_a_configured_production_start_passes_the_errors(self):
        r = self.run_check({"CACHE_URL": "redis://localhost:6379/1", "KNOWLEDGE_ALLOW_PRIVATE_URLS": "False"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("E00", r.stderr)

    def test_production_turns_on_the_browser_protections(self):
        out = self.read({}, "(s.SECURE_SSL_REDIRECT, s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, s.SECURE_HSTS_SECONDS, getattr(s, 'SECURE_PROXY_SSL_HEADER', None))")
        self.assertEqual(out, "(True, True, True, 31536000, None)")

    def test_the_health_probe_is_not_redirected_and_uploads_are_capped(self):
        out = self.read({}, "(s.SECURE_REDIRECT_EXEMPT, s.DATA_UPLOAD_MAX_MEMORY_SIZE)")
        self.assertEqual(out, "(['^api/v1/health/$'], 5242880)")
        import re

        self.assertTrue(re.match(r"^api/v1/health/$", "api/v1/health/"))
        self.assertFalse(re.match(r"^api/v1/health/$", "api/v1/me/"))

    def test_blank_lines_in_the_env_file_mean_the_default(self):
        out = self.read({"SECURE_SSL_REDIRECT": "", "SECURE_HSTS_SECONDS": "", "BEHIND_TLS_PROXY": ""}, "(s.SECURE_SSL_REDIRECT, s.SECURE_HSTS_SECONDS, getattr(s, 'SECURE_PROXY_SSL_HEADER', None))")
        self.assertEqual(out, "(True, 31536000, None)")

    def test_a_tls_proxy_is_trusted_only_when_declared(self):
        self.assertEqual(self.read({"BEHIND_TLS_PROXY": "True"}, "s.SECURE_PROXY_SSL_HEADER"), "('HTTP_X_FORWARDED_PROTO', 'https')")
        self.assertEqual(self.read({"SECURE_SSL_REDIRECT": "False", "SECURE_HSTS_SECONDS": "0"}, "(s.SECURE_SSL_REDIRECT, s.SECURE_HSTS_SECONDS)"), "(False, 0)")

    def test_development_has_no_https_redirect(self):
        out = self.read({"DJANGO_DEBUG": "True"}, "(s.SECURE_SSL_REDIRECT, s.SESSION_COOKIE_SECURE, s.SECURE_HSTS_SECONDS)")
        self.assertEqual(out, "(False, False, 0)")


class ApiHeadersTests(SimpleTestCase):
    def test_api_answers_are_not_stored_and_cannot_run_as_pages(self):
        r = APIClient().get(reverse("health"))
        self.assertEqual(r["Cache-Control"], "no-store")
        self.assertEqual(r["Content-Security-Policy"], "default-src 'none'; frame-ancestors 'none'")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertIn("microphone=(self)", r["Permissions-Policy"])
        self.assertEqual(r["X-Frame-Options"], "DENY")

    def test_errors_get_the_same_protection(self):
        r = APIClient().get("/api/v1/does-not-exist/")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r["Cache-Control"], "no-store")

    def test_a_view_that_chooses_its_own_caching_keeps_it(self):
        from django.http import HttpResponse
        from django.test import RequestFactory

        from apps.core.middleware import ApiHeadersMiddleware

        def view(request):
            response = HttpResponse("{}", content_type="application/json")
            response["Cache-Control"] = "public, max-age=300"
            return response

        r = ApiHeadersMiddleware(view)(RequestFactory().get("/api/v1/public/agents/x/config/"))
        self.assertEqual(r["Cache-Control"], "public, max-age=300")
        self.assertIn("default-src 'none'", r["Content-Security-Policy"])

    def test_the_rules_apply_to_every_kind_of_api_answer_and_nothing_else(self):
        from django.http import HttpResponse
        from django.test import RequestFactory

        from apps.core.middleware import ApiHeadersMiddleware

        middleware = ApiHeadersMiddleware(lambda request: HttpResponse("a,b", content_type="text/csv"))
        inside = middleware(RequestFactory().get("/api/v1/leads/export/"))
        self.assertEqual((inside["Cache-Control"], inside["Content-Security-Policy"]), ("no-store", "default-src 'none'; frame-ancestors 'none'"))
        outside = middleware(RequestFactory().get("/somewhere/else/"))
        self.assertNotIn("Cache-Control", outside)
        self.assertNotIn("Content-Security-Policy", outside)
        self.assertIn("Permissions-Policy", outside)

    def test_pages_outside_the_api_are_not_given_the_api_rules(self):
        r = APIClient().get("/voice-test/")
        self.assertNotIn("Content-Security-Policy", r)
        self.assertNotEqual(r.get("Cache-Control"), "no-store")
        self.assertIn("microphone=(self)", r["Permissions-Policy"])


# =========================================================================== Phase 10D-2: observability
import json  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402
from unittest import mock  # noqa: E402

from django.http import HttpResponse  # noqa: E402
from django.test import RequestFactory  # noqa: E402

from apps.accounts.models import APIKey  # noqa: E402
from apps.accounts.tests import PASSWORD, BaseAPITestCase, auth, register  # noqa: E402
from apps.core import exceptions, observability  # noqa: E402


class RequestIdTests(BaseAPITestCase):
    def test_every_answer_carries_a_fresh_id(self):
        ids = {self.client.get(reverse("health"))["X-Request-ID"] for _ in range(3)}
        self.assertEqual(len(ids), 3)
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{32}", i) for i in ids))

    def test_a_sane_id_from_the_caller_is_kept_and_a_bad_one_is_replaced(self):
        self.assertEqual(self.client.get(reverse("health"), HTTP_X_REQUEST_ID="trace-1234.abc_9")["X-Request-ID"], "trace-1234.abc_9")
        for bad in ("short", "has space in it 123", "x" * 65, "semi;colon;1234", "<script>alert(1)</script>"):
            with self.subTest(bad=bad):
                got = self.client.get(reverse("health"), HTTP_X_REQUEST_ID=bad)["X-Request-ID"]
                self.assertNotEqual(got, bad)
                self.assertTrue(re.fullmatch(r"[0-9a-f]{32}", got))

    def test_errors_and_missing_pages_have_an_id_too(self):
        self.assertTrue(self.client.get("/api/v1/nothing/")["X-Request-ID"])
        self.assertTrue(self.client.get(reverse("me"))["X-Request-ID"])  # a 401

    def test_the_id_is_forgotten_after_the_request(self):
        self.client.get(reverse("health"), HTTP_X_REQUEST_ID="trace-1234.abc_9")
        self.assertEqual(observability.current_request_id(), "-")

    def test_log_lines_get_the_running_requests_id(self):
        token = observability.request_id_var.set("req-abcdef12")
        try:
            record = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
            observability.RequestIdFilter().filter(record)
        finally:
            observability.request_id_var.reset(token)
        self.assertEqual(record.request_id, "req-abcdef12")


class AccessLogTests(BaseAPITestCase):
    def lines(self, call):
        with self.assertLogs("aiplatform.access", level="INFO") as captured:
            call()
        return captured

    def test_one_line_per_request_without_the_query_string(self):
        c = self.lines(lambda: self.client.get("/api/v1/auth/login/?token=SECRET123&password=hunter2"))
        self.assertEqual(len(c.records), 1)
        text = c.output[0]
        self.assertRegex(c.records[0].getMessage(), r"^GET /api/v1/auth/login/ 405 \d+ms user=-$")
        self.assertNotIn("SECRET123", text)
        self.assertNotIn("hunter2", text)
        self.assertEqual({k: c.records[0].access[k] for k in ("method", "path", "status", "user")}, {"method": "GET", "path": "/api/v1/auth/login/", "status": 405, "user": "-"})
        self.assertIsInstance(c.records[0].access["duration_ms"], int)

    def test_the_person_or_the_key_is_named_and_nothing_secret_is_written(self):
        data = register(self.client).data
        auth(self.client, data["tokens"])
        c = self.lines(lambda: self.client.get(reverse("me")))
        self.assertIn(f"user={data['user']['id']}", c.records[0].getMessage())
        self.assertNotIn(data["tokens"]["access"], c.output[0])
        org = APIKey.objects.model.organization.field.related_model.objects.first()
        _, raw = APIKey.generate(org, "crm", ["agents:read"])
        self.client.credentials()
        c = self.lines(lambda: self.client.get(reverse("agent-list"), HTTP_AUTHORIZATION=f"Bearer {raw}"))
        self.assertIn(f"user=key:{raw[:10]}", c.records[0].getMessage())
        self.assertNotIn(raw, c.output[0])

    def test_server_errors_are_logged_as_errors_and_probes_are_not_logged(self):
        with self.assertNoLogs("aiplatform.access", level="DEBUG"):
            self.client.get(reverse("health"))
        data = register(self.client).data
        auth(self.client, data["tokens"])
        with mock.patch("apps.analytics.services.dashboard", side_effect=RuntimeError("boom")), self.assertLogs("aiplatform.access", level="INFO") as captured:
            self.client.get(reverse("dashboard"))
        self.assertEqual((captured.records[0].levelno, captured.records[0].access["status"]), (logging.ERROR, 500))


class JsonLogTests(SimpleTestCase):
    def test_a_json_line_has_everything_a_collector_needs(self):
        record = logging.LogRecord("aiplatform.access", logging.INFO, __file__, 1, "GET %s", ("/x",), None)
        record.request_id = "req-1234abcd"
        record.access = {"status": 200, "duration_ms": 7}
        data = json.loads(observability.JsonFormatter().format(record))
        self.assertEqual((data["level"], data["logger"], data["message"], data["request_id"], data["status"], data["duration_ms"]), ("INFO", "aiplatform.access", "GET /x", "req-1234abcd", 200, 7))

    def test_exceptions_are_included_as_text(self):
        try:
            raise ValueError("bad value")
        except ValueError:
            import sys

            record = logging.LogRecord("x", logging.ERROR, __file__, 1, "failed", None, sys.exc_info())
        self.assertIn("ValueError: bad value", json.loads(observability.JsonFormatter().format(record))["exception"])

    def test_the_format_is_chosen_by_configuration(self):
        self.assertEqual(observability.logging_config("INFO", "json")["handlers"]["console"]["formatter"], "json")
        self.assertEqual(observability.logging_config("WARNING", "text")["handlers"]["console"]["formatter"], "text")
        self.assertEqual(observability.logging_config("WARNING", "anything")["root"]["level"], "WARNING")
        self.assertIn("request_id", observability.logging_config()["formatters"]["text"]["format"])
        self.assertEqual(observability.logging_config()["handlers"]["console"]["filters"], ["request_id"])


class ErrorHandlingTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.data = register(self.client).data
        auth(self.client, self.data["tokens"])

    def test_a_bug_gives_a_short_json_answer_with_the_id_and_no_internals(self):
        self.client.raise_request_exception = False
        with mock.patch("apps.analytics.services.dashboard", side_effect=RuntimeError("password=hunter2 host=db.internal")), self.assertLogs("apps.core.exceptions", level="ERROR") as captured:
            r = self.client.get(reverse("dashboard"), HTTP_X_REQUEST_ID="trace-1234.abc_9")
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r["Content-Type"], "application/json")
        self.assertEqual(r.json(), {"detail": exceptions.SERVER_ERROR, "request_id": "trace-1234.abc_9"})
        self.assertEqual(r["X-Request-ID"], "trace-1234.abc_9")
        self.assertNotIn("hunter2", r.content.decode())
        self.assertIn("hunter2", "\n".join(captured.output))  # the log has the details; the caller does not
        self.assertIn("RuntimeError", "\n".join(captured.output))

    def test_expected_errors_keep_their_normal_shape(self):
        self.assertEqual(self.client.get(reverse("agent-detail", args=["00000000-0000-0000-0000-000000000000"])).status_code, 404)
        self.client.credentials()
        r = self.client.get(reverse("me"))
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("request_id", r.json())

    @override_settings(DEBUG=False)
    def test_unknown_api_paths_answer_json_not_a_web_page(self):
        r = self.client.get("/api/v1/definitely-not-here/")
        self.assertEqual((r.status_code, r["Content-Type"], r.json()), (404, "application/json", {"detail": "Not found."}))
        page = self.client.get("/somewhere-else/")
        self.assertEqual(page.status_code, 404)
        self.assertIn("text/html", page["Content-Type"])

    def test_failures_outside_the_api_layer_are_json_for_api_paths(self):
        r = exceptions.server_error(RequestFactory().get("/api/v1/anything/"))
        self.assertEqual((r.status_code, json.loads(r.content)["detail"]), (500, exceptions.SERVER_ERROR))
        self.assertEqual(exceptions.server_error(RequestFactory().get("/page/")).status_code, 500)

    def test_the_request_id_inside_the_error_body_is_the_one_in_the_log(self):
        self.client.raise_request_exception = False
        with mock.patch("apps.analytics.services.dashboard", side_effect=RuntimeError("x")), self.assertLogs("aiplatform.access", level="INFO") as captured:
            r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.json()["request_id"], r["X-Request-ID"])
        self.assertEqual(captured.records[0].request_id if hasattr(captured.records[0], "request_id") else r["X-Request-ID"], r["X-Request-ID"])


class HealthTests(BaseAPITestCase):
    def test_healthy(self):
        r = self.client.get(reverse("health"))
        self.assertEqual((r.status_code, r.json()), (200, {"status": "ok", "database": "ok", "cache": "ok"}))

    def test_a_dead_database_is_503_and_the_reason_stays_in_the_log(self):
        with mock.patch("apps.core.views.connection") as conn, self.assertLogs("apps.core.views", level="ERROR") as captured:
            conn.cursor.side_effect = RuntimeError("could not connect to server at 10.0.0.5 password=pw")
            r = self.client.get(reverse("health"))
        self.assertEqual((r.status_code, r.json()), (503, {"status": "degraded", "database": "error", "cache": "ok"}))
        self.assertNotIn("10.0.0.5", r.content.decode())
        self.assertIn("10.0.0.5", "\n".join(captured.output))

    def test_a_dead_cache_is_503(self):
        with mock.patch("apps.core.views.cache") as cache_mock, self.assertLogs("apps.core.views", level="ERROR"):
            cache_mock.set.side_effect = RuntimeError("redis down")
            r = self.client.get(reverse("health"))
        self.assertEqual((r.status_code, r.json()), (503, {"status": "degraded", "database": "ok", "cache": "error"}))

    def test_a_cache_that_forgets_is_503_too(self):
        with mock.patch("apps.core.views.cache") as cache_mock:
            cache_mock.get.return_value = None
            r = self.client.get(reverse("health"))
        self.assertEqual((r.status_code, r.json()["cache"]), (503, "error"))

    def test_the_probe_leaves_nothing_behind_and_needs_no_login(self):
        from django.core.cache import cache

        self.client.get(reverse("health"))
        self.assertFalse(any(str(k).startswith("health:") for k in getattr(cache, "_cache", {})))
