"""Django settings for the AI Conversational Platform."""
import os
import sys
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    value = os.getenv(name, "").strip()
    return default if value == "" else value.lower() in ("1", "true", "yes", "on")  # empty (as in a blank .env line) = the default


def env_int(name, default):
    value = os.getenv(name, "").strip()
    return default if value == "" else int(value)


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-insecure-key-change-me-in-production-0123456789")
DEBUG = env_bool("DJANGO_DEBUG", True)
if not DEBUG and SECRET_KEY.startswith("dev-insecure"):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY to a long random value when DJANGO_DEBUG is off.")
ALLOWED_HOSTS = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "*").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    # Third party
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "drf_spectacular",
    # Platform apps
    "apps.core",
    "apps.accounts",
    "apps.websites",
    "apps.knowledge",
    "apps.agents",
    "apps.conversations",
    "apps.widget",
    "apps.voice",
    "apps.analytics",
    "apps.platformadmin",
]

MIDDLEWARE = [
    "apps.core.observability.RequestIdMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.ApiHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

from urllib.parse import parse_qs, unquote, urlparse


def _database_from_url(url: str) -> dict:
    parsed = urlparse(url)
    options = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}
    cfg = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "localhost",
        "PORT": str(parsed.port or 5432),
    }
    if options:
        cfg["OPTIONS"] = options
    return cfg


_DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DATABASES = {
    "default": _database_from_url(_DATABASE_URL)
    if _DATABASE_URL
    else {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "aiplatform"),
        "USER": os.getenv("POSTGRES_USER", "aiplatform"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "aiplatform"),
        "HOST": os.getenv("POSTGRES_HOST", "localhost"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
    }
}

# --- Cache: rate limits and per-agent budgets live here, so with several server processes it MUST be shared ---
# CACHE_URL=redis://redis:6379/1 shares it through Redis. Without it each process keeps its own counters (fine for one
# process in development; limits would be that many times looser in production, which the deployment checks refuse).
CACHE_URL = os.getenv("CACHE_URL", "")


def build_caches(url):
    if url.startswith(("redis://", "rediss://")):
        return {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": url}}
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


CACHES = build_caches(CACHE_URL)
ALLOW_LOCAL_CACHE = env_bool("ALLOW_LOCAL_CACHE", False)  # production with exactly one server process may say so

# --- HTTPS and browser protections (switched on automatically when DJANGO_DEBUG is off) ---
BEHIND_TLS_PROXY = env_bool("BEHIND_TLS_PROXY", False)  # True = a proxy (nginx, a load balancer) ends HTTPS and sets X-Forwarded-Proto
if BEHIND_TLS_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", not DEBUG)
SECURE_REDIRECT_EXEMPT = [r"^api/v1/health/$"]  # load balancers probe over plain HTTP
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
SECURE_HSTS_SECONDS = env_int("SECURE_HSTS_SECONDS", 0 if DEBUG else 31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]  # e.g. https://api.example.com
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # largest JSON body or form accepted (uploaded files have their own limit)

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Django REST Framework (API-first) ---
# How many proxies (nginx, a load balancer) sit between visitors and the app. The client address, used for rate limits and
# login lockout, is then read from the right place in X-Forwarded-For; without this a visitor could invent the header.
# Empty = unknown (fine in development). nginx alone = 1; a load balancer plus nginx = 2.
NUM_PROXIES = env_int("NUM_PROXIES", -1)
NUM_PROXIES = None if NUM_PROXIES < 0 else NUM_PROXIES
REST_FRAMEWORK = {
    "NUM_PROXIES": NUM_PROXIES,
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.apikeys.JWTOrApiKeyAuthentication"],
    "DEFAULT_THROTTLE_CLASSES": ["apps.accounts.apikeys.ApiKeyThrottle"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    # "auth" protects register/login/forgot-password from brute force (per client IP)
    "DEFAULT_THROTTLE_RATES": {"anon": "60/min", "user": "600/min", "auth": "20/min", "playground": "30/min", "widget": "30/min", "widget_read": "120/min", "voice": "20/min", "voice_turn": "60/min", "api_key": "120/min"},
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,  # a used refresh token is revoked, so logout ends the whole chain
}
# API keys and plans (Phase 10B)
API_KEYS_MAX_PER_ORG = int(os.getenv("API_KEYS_MAX_PER_ORG", "20"))
PLAN_LIMITS_ENFORCED = env_bool("PLAN_LIMITS_ENFORCED", False)  # usage is always reported; limits only block when this is on

# Speech (Phase 8)
HANDOFF_DELIVER_INLINE = env_bool("HANDOFF_DELIVER_INLINE", False)  # True = notify the team inside the request (no Celery)
WIDGET_AGENT_HOURLY_LEADS = int(os.getenv("WIDGET_AGENT_HOURLY_LEADS", "100"))  # most contact forms one agent accepts per hour
CHAT_STALE_CONVERSATION_SECONDS = int(os.getenv("CHAT_STALE_CONVERSATION_SECONDS", "86400"))  # a chat nobody wrote in for this long is closed
VOICE_STALE_CALL_SECONDS = int(os.getenv("VOICE_STALE_CALL_SECONDS", "300"))  # a call untouched this long is closed as abandoned
SPEECH_MAX_AUDIO_BYTES = 10 * 1024 * 1024  # longest recording accepted for transcription
SPEECH_POLL_INTERVAL = 1.0  # providers that transcribe in the background (AssemblyAI) are asked again this often (seconds)
SPEECH_POLL_TIMEOUT = 60  # and given up on after this long

# Embed widget (Phase 7)
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "")  # address visitors use to reach this server, e.g. https://api.example.com
WIDGET_AGENT_HOURLY_LIMIT = int(os.getenv("WIDGET_AGENT_HOURLY_LIMIT", "600"))  # visitor messages per agent per hour

# Chat engine (Phase 6)
CHAT_HISTORY_MESSAGES = 12  # earlier messages sent to the model with each question
CHAT_TOP_K = 5  # knowledge passages used per answer
CHAT_MIN_SCORE = 0.1  # passages less similar than this are not used
CHAT_MAX_MESSAGE_CHARS = 2000
CHAT_MAX_CONVERSATION_MESSAGES = 200  # a single conversation cannot run up unlimited cost
SPECTACULAR_SETTINGS = {
    "TITLE": "AI Conversational Platform API",
    "DESCRIPTION": "Multi-tenant AI chatbot and voice agent platform",
    "VERSION": "0.1.0",
    "ENUM_NAME_OVERRIDES": {
        "AgentStatusEnum": "apps.agents.models.Agent.Status",
        "ConversationStatusEnum": "apps.conversations.models.Conversation.Status",
    },
}

# --- CORS: dashboard origins. The public widget endpoints get their own per-agent check in Phase 7. ---
CORS_ALLOWED_ORIGINS = [o for o in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000").split(",") if o]

# --- Celery (crawling, indexing, async jobs) ---
CELERY_BROKER_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
CELERY_TASK_TRACK_STARTED = True
CELERY_BEAT_SCHEDULE = {
    "close-forgotten-chats": {"task": "conversations.close_stale", "schedule": 300.0},
    "close-abandoned-calls": {"task": "voice.close_stale_calls", "schedule": 300.0},
    "purge-old-data": {"task": "core.purge_old_data", "schedule": 86400.0},
}

# --- Abuse limits and data lifecycle (Phase 10D) ---
LOGIN_MAX_FAILURES = env_int("LOGIN_MAX_FAILURES", 10)  # per email + client address
LOGIN_LOCK_SECONDS = env_int("LOGIN_LOCK_SECONDS", 900)
LOGIN_MAX_FAILURES_PER_EMAIL = env_int("LOGIN_MAX_FAILURES_PER_EMAIL", 50)  # per email, all addresses
LOGIN_EMAIL_WINDOW_SECONDS = env_int("LOGIN_EMAIL_WINDOW_SECONDS", 3600)
EMAILS_PER_ADDRESS_PER_HOUR = env_int("EMAILS_PER_ADDRESS_PER_HOUR", 5)  # password reset / verification emails
AGENT_LOG_RETENTION_DAYS = env_int("AGENT_LOG_RETENTION_DAYS", 90)  # 0 = keep forever
PLATFORM_LOG_RETENTION_DAYS = env_int("PLATFORM_LOG_RETENTION_DAYS", 180)

# --- Email (verification + password reset, Phase 2) ---
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "no-reply@platform.example.com")
# SMTP server, used when EMAIL_BACKEND is django.core.mail.backends.smtp.EmailBackend (see .env.prod.example)
EMAIL_HOST = os.getenv("EMAIL_HOST", "localhost")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)  # port 465 style; turn EMAIL_USE_TLS off when using it
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 10)  # a dead mail server must not hang a request
BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()  # optional HTTPS email API (works on hosts that block SMTP ports)
EMAIL_WEBHOOK_URL = os.getenv("EMAIL_WEBHOOK_URL", "").strip()  # optional HTTPS email webhook (e.g. Google Apps Script)
EMAIL_WEBHOOK_SECRET = os.getenv("EMAIL_WEBHOOK_SECRET", "").strip()
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")

# --- AI providers: keys come from env, which feeds the provider layer (Phase 5) ---
AI_PROVIDERS = {
    "openai": {"api_key": os.getenv("OPENAI_API_KEY", "")},
    "anthropic": {"api_key": os.getenv("ANTHROPIC_API_KEY", "")},
    "google": {"api_key": os.getenv("GOOGLE_API_KEY", "")},
    "deepgram": {"api_key": os.getenv("DEEPGRAM_API_KEY", "")},
    "assemblyai": {"api_key": os.getenv("ASSEMBLYAI_API_KEY", "")},
    "elevenlabs": {"api_key": os.getenv("ELEVENLABS_API_KEY", "")},
    "azure": {"api_key": os.getenv("AZURE_SPEECH_KEY", ""), "region": os.getenv("AZURE_SPEECH_REGION", "")},
}
# --- AI provider layer (Phase 5) ---
# Empty = pick automatically (first provider that has an API key, otherwise the built-in "demo" model).
DEFAULT_LLM_PROVIDER = os.getenv("DEFAULT_LLM_PROVIDER", "")
# Model names change often: these are only the defaults offered for new agents. Any model id can be typed in.
AI_DEFAULT_MODELS = {
    "openai": os.getenv("OPENAI_DEFAULT_MODEL", "gpt-4.1-mini"),
    "anthropic": os.getenv("ANTHROPIC_DEFAULT_MODEL", "claude-haiku-5-5"),
    "google": os.getenv("GOOGLE_DEFAULT_MODEL", "gemini-3.5-flash"),
    "local": os.getenv("LOCAL_LLM_DEFAULT_MODEL", "llama3.1"),
}
# "Local / self-hosted" = any OpenAI-compatible server (Ollama, vLLM, LM Studio ...). Set by the server admin only.
LOCAL_LLM_BASE_URL = os.getenv("LOCAL_LLM_BASE_URL", "")  # e.g. http://host.docker.internal:11434/v1
LOCAL_LLM_API_KEY = os.getenv("LOCAL_LLM_API_KEY", "")
AI_REQUEST_TIMEOUT = float(os.getenv("AI_REQUEST_TIMEOUT", "60"))  # seconds per provider call
AI_RETRY_BACKOFF = float(os.getenv("AI_RETRY_BACKOFF", "0.5"))  # seconds, doubled on each retry

# --- Knowledge base pipeline ---
# "auto" = OpenAI embeddings when OPENAI_API_KEY is set, otherwise the built-in local embedding (no key needed,
# fine for development; use OpenAI for real answer quality). "openai" / "local" force one of them.
# Changing the embedding model later needs a re-sync of the sources (old vectors are ignored, not mixed).
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "auto")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
KNOWLEDGE_INDEX_INLINE = env_bool("KNOWLEDGE_INDEX_INLINE", False)  # True = index inside the request (no Celery)
KNOWLEDGE_ALLOW_PRIVATE_URLS = env_bool("KNOWLEDGE_ALLOW_PRIVATE_URLS", False)  # SSRF guard; only for local dev
KNOWLEDGE_CRAWL_DELAY = float(os.getenv("KNOWLEDGE_CRAWL_DELAY", "0.3"))  # seconds between page requests
KNOWLEDGE_MAX_UPLOAD_MB = 10
CELERY_TASK_PUBLISH_RETRY_POLICY = {"max_retries": 2, "interval_start": 0, "interval_step": 0.2, "interval_max": 1}

# --- Test run tweaks ---
TESTING = "test" in sys.argv
if TESTING:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    EMBEDDING_PROVIDER = "local"
    KNOWLEDGE_CRAWL_DELAY = 0
    KNOWLEDGE_INDEX_INLINE = True
    HANDOFF_DELIVER_INLINE = True
    AI_PROVIDERS = {name: {**cfg, "api_key": ""} for name, cfg in AI_PROVIDERS.items()}
    LOCAL_LLM_BASE_URL = ""
    DEFAULT_LLM_PROVIDER = ""
    AI_RETRY_BACKOFF = 0
    SPEECH_POLL_INTERVAL = 0

# LOG_FORMAT=json writes one JSON object per line (for log collectors); every line carries the request id.
from apps.core.observability import logging_config  # noqa: E402

LOGGING = logging_config(os.getenv("LOG_LEVEL", "INFO"), os.getenv("LOG_FORMAT", "text"))
