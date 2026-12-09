"""
Refuse to run in production with settings that are unsafe. Registered as Django system checks, so they run with
`manage.py check` and before `migrate` / `runserver`; the production start-up runs `manage.py check` first, so a bad
configuration stops the deploy instead of going live. Nothing here applies while DJANGO_DEBUG is on (development).
"""
from django.conf import settings
from django.core.checks import Error, Warning, register

PLACEHOLDER_DOMAINS = ("example.com", "platform.example.com")


def _is_https(url):
    return url.lower().startswith("https://")


def _placeholders():
    """Names of settings still holding the CHANGE_ME text from .env.prod.example."""
    values = {
        "DJANGO_SECRET_KEY": settings.SECRET_KEY, "POSTGRES_PASSWORD": settings.DATABASES["default"].get("PASSWORD", ""),
        "DJANGO_ALLOWED_HOSTS": ",".join(settings.ALLOWED_HOSTS), "CACHE_URL": str(settings.CACHES["default"].get("LOCATION", "")),
        "PUBLIC_BASE_URL": settings.PUBLIC_BASE_URL, "FRONTEND_URL": settings.FRONTEND_URL,
        "CORS_ALLOWED_ORIGINS": ",".join(settings.CORS_ALLOWED_ORIGINS), "CSRF_TRUSTED_ORIGINS": ",".join(getattr(settings, "CSRF_TRUSTED_ORIGINS", [])),
        "DEFAULT_FROM_EMAIL": settings.DEFAULT_FROM_EMAIL, "EMAIL_HOST": getattr(settings, "EMAIL_HOST", ""),
        "EMAIL_HOST_USER": getattr(settings, "EMAIL_HOST_USER", ""), "EMAIL_HOST_PASSWORD": getattr(settings, "EMAIL_HOST_PASSWORD", ""),
    }  # fmt: skip
    return [name for name, value in values.items() if "CHANGE_ME" in str(value)]


@register()
def production_settings(app_configs, **kwargs):
    if settings.DEBUG or getattr(settings, "TESTING", False):  # the test runner switches DEBUG off, which must not trip these
        return []
    found = []
    hosts = [h for h in settings.ALLOWED_HOSTS if h]
    if not hosts or "*" in hosts:
        found.append(Error("DJANGO_ALLOWED_HOSTS is empty or '*'.", hint="List the real host names, e.g. api.example.com.", id="aiplatform.E001"))
    if settings.CACHES["default"]["BACKEND"].endswith("LocMemCache") and not settings.ALLOW_LOCAL_CACHE:
        found.append(Error(
            "The cache is per process (CACHE_URL is not set), so rate limits and per-agent budgets are not shared between server processes.",
            hint="Set CACHE_URL=redis://... (or ALLOW_LOCAL_CACHE=True if you run exactly one server process).", id="aiplatform.E002",
        ))  # fmt: skip
    if len(settings.SECRET_KEY) < 32:
        found.append(Error("DJANGO_SECRET_KEY is shorter than 32 characters.", hint="Use a long random value.", id="aiplatform.E003"))
    if settings.DATABASES["default"]["PASSWORD"] in ("", "aiplatform"):
        found.append(Error("The database password is the default one.", hint="Set POSTGRES_PASSWORD.", id="aiplatform.E004"))
    if settings.KNOWLEDGE_ALLOW_PRIVATE_URLS:
        found.append(Error("KNOWLEDGE_ALLOW_PRIVATE_URLS is on: customers could make the server fetch internal addresses.", hint="Turn it off.", id="aiplatform.E005"))

    if settings.EMAIL_BACKEND.endswith(("console.EmailBackend", "locmem.EmailBackend", "dummy.EmailBackend", "filebased.EmailBackend")):
        found.append(Warning("Emails are not really sent (console/test email backend): verification and password-reset mails will not arrive.", hint="Set EMAIL_BACKEND and the SMTP settings.", id="aiplatform.W001"))
    if any(domain in settings.DEFAULT_FROM_EMAIL for domain in PLACEHOLDER_DOMAINS):
        found.append(Warning("DEFAULT_FROM_EMAIL is still the placeholder address.", id="aiplatform.W002"))
    if not _is_https(settings.FRONTEND_URL):
        found.append(Warning("FRONTEND_URL is not an https address (links in emails would be insecure or wrong).", id="aiplatform.W003"))
    if not settings.PUBLIC_BASE_URL or not _is_https(settings.PUBLIC_BASE_URL):
        found.append(Warning("PUBLIC_BASE_URL is empty or not https, so the embed code may point to the wrong address.", id="aiplatform.W004"))
    if any("localhost" in origin or "127.0.0.1" in origin for origin in settings.CORS_ALLOWED_ORIGINS):
        found.append(Warning("CORS_ALLOWED_ORIGINS still lists localhost.", id="aiplatform.W005"))
    if not settings.SECURE_SSL_REDIRECT:
        found.append(Warning("SECURE_SSL_REDIRECT is off: plain HTTP is not redirected to HTTPS.", id="aiplatform.W006"))
    if not settings.AI_PROVIDERS or not any(cfg.get("api_key") for cfg in settings.AI_PROVIDERS.values()):
        found.append(Warning("No AI provider key is set: agents can only use the built-in demo model.", id="aiplatform.W007"))
    leftovers = _placeholders()
    if leftovers:
        found.append(Error("These settings still hold a CHANGE_ME placeholder: " + ", ".join(leftovers) + ".", hint="Edit .env.prod and fill in real values.", id="aiplatform.E006"))
    if getattr(settings, "NUM_PROXIES", None) is None:
        found.append(Warning("NUM_PROXIES is not set: visitors could fake their address with an X-Forwarded-For header and dodge rate limits and the login lock. Set it to the number of proxies in front of the app (nginx alone = 1).", id="aiplatform.W008"))
    return found
