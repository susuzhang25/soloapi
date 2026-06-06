import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from corsheaders.defaults import default_headers
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent

load_dotenv(PROJECT_ROOT / ".env")

IS_TESTING = "PYTEST_CURRENT_TEST" in os.environ or any("pytest" in arg for arg in sys.argv)

# ── 环境检测 ──────────────────────────────────────────────────────────────
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
IS_PRODUCTION = ENVIRONMENT == "production"
IS_DEVELOPMENT = ENVIRONMENT == "development"
IS_STAGING = ENVIRONMENT == "staging"


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in ("true", "1", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_optional_int(name: str, default: int | None) -> int | None:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    if value.lower() in {"none", "null", "unlimited"}:
        return None
    try:
        return int(value)
    except ValueError:
        return default


def _build_postgres_config(parsed_url=None) -> dict:
    conn_max_age_default = 0 if IS_TESTING else 60
    if parsed_url is not None:
        query = parse_qs(parsed_url.query)
        options = {}
        sslmode = query.get("sslmode", [""])[-1] or os.getenv("DB_SSLMODE", "")
        if sslmode:
            options["sslmode"] = sslmode
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed_url.path.lstrip("/")) or os.getenv("DB_NAME", "soloapi"),
            "USER": unquote(parsed_url.username or os.getenv("DB_USER", "soloapi")),
            "PASSWORD": unquote(parsed_url.password or os.getenv("DB_PASSWORD", "")),
            "HOST": parsed_url.hostname or os.getenv("DB_HOST", "127.0.0.1"),
            "PORT": str(parsed_url.port or os.getenv("DB_PORT", "5432")),
            "CONN_MAX_AGE": _env_int("DB_CONN_MAX_AGE", conn_max_age_default),
            "OPTIONS": options,
        }

    options = {}
    sslmode = os.getenv("DB_SSLMODE", "")
    if sslmode:
        options["sslmode"] = sslmode
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "soloapi"),
        "USER": os.getenv("DB_USER", "soloapi"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
        "CONN_MAX_AGE": _env_int("DB_CONN_MAX_AGE", conn_max_age_default),
        "OPTIONS": options,
    }


def _build_database_config() -> dict:
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url:
        parsed = urlparse(database_url)
        scheme = parsed.scheme.split("+", 1)[0].lower()
        if scheme in {"postgres", "postgresql", "psql"}:
            return _build_postgres_config(parsed)
        raise ValueError("DATABASE_URL must use a PostgreSQL scheme: postgres:// or postgresql://")

    return _build_postgres_config()


_raw_key = os.getenv("DJANGO_SECRET_KEY", "")
if not _raw_key:
    if IS_TESTING:
        _raw_key = "django-insecure-test-only-not-for-production"
    elif IS_DEVELOPMENT:
        _raw_key = "django-insecure-dev-only-change-in-production"
    else:
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY is required in production. Set it in your .env file with a secure random value."
        )

# 生产环境额外检查
if IS_PRODUCTION and _raw_key in [
    "change-me-in-production",
    "django-insecure-dev-only-change-in-production",
    "dev-secret-key",
]:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be changed from default value in production")

SECRET_KEY = _raw_key

# ── DEBUG 配置（生产环境强制关闭）──────────────────────────────────────
if IS_PRODUCTION:
    DEBUG = False
else:
    DEBUG = _env_bool("DEBUG", default=True)

# ── ALLOWED_HOSTS 配置（生产环境必须明确指定）─────────────────────────
if IS_PRODUCTION:
    allowed_hosts_str = os.getenv("ALLOWED_HOSTS", "")
    if not allowed_hosts_str or allowed_hosts_str == "*":
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured(
            "ALLOWED_HOSTS must be explicitly set in production. Example: ALLOWED_HOSTS=api.example.com,www.example.com"
        )
    ALLOWED_HOSTS = [h.strip() for h in allowed_hosts_str.split(",") if h.strip()]
else:
    ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1,*").split(",")
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
TRUSTED_PROXY_IPS = [
    ip.strip()
    for ip in os.getenv(
        "TRUSTED_PROXY_IPS",
        "127.0.0.1,::1",
    ).split(",")
    if ip.strip()
]
MBD_WEBHOOK_ALLOWED_IPS = [
    ip.strip() for ip in os.getenv("MBD_WEBHOOK_ALLOWED_IPS", "49.233.5.148,140.143.158.124").split(",") if ip.strip()
]
MBD_WEBHOOK_TRUSTED_PROXY_IPS = [
    ip.strip()
    for ip in os.getenv(
        "MBD_WEBHOOK_TRUSTED_PROXY_IPS",
        "127.0.0.1,::1",
    ).split(",")
    if ip.strip()
]

HTTPX_MAX_CONNECTIONS = _env_int("HTTPX_MAX_CONNECTIONS", 200)
HTTPX_MAX_KEEPALIVE_CONNECTIONS = _env_int("HTTPX_MAX_KEEPALIVE_CONNECTIONS", 100)
HTTPX_KEEPALIVE_EXPIRY = _env_int("HTTPX_KEEPALIVE_EXPIRY", 30)

# Responses API clients commonly inline uploaded images as base64 JSON. Django's
# default 2.5 MiB request-body cap rejects those before the gateway can proxy them.
DATA_UPLOAD_MAX_MEMORY_SIZE = _env_optional_int("DATA_UPLOAD_MAX_MEMORY_SIZE", 64 * 1024 * 1024)

TASK_BACKEND = os.getenv(
    "TASK_BACKEND",
    "django_tasks_redis.RedisTaskBackend"
    if os.getenv("REDIS_URL")
    else "django.tasks.backends.immediate.ImmediateBackend",
)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.users",
    "apps.workspaces",
    "apps.wallet",
    "apps.billing",
    "apps.products",
    "apps.agents",
    "apps.databases",
    "apps.payment",
    "gateway",
    "corsheaders",
]

if TASK_BACKEND.startswith("django_tasks_redis."):
    INSTALLED_APPS.append("django_tasks_redis")

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "soloapi.middleware.RequestTraceMiddleware",
]

ROOT_URLCONF = "soloapi.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "soloapi.wsgi.application"
ASGI_APPLICATION = "soloapi.asgi.application"

DATABASES = {
    "default": _build_database_config(),
}

AUTH_PASSWORD_VALIDATORS = []

AUTH_USER_MODEL = "users.User"

LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_I18N = False
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "collected_static"

STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

_frontend_dist = BASE_DIR / "frontend_dist"
if _frontend_dist.is_dir():
    WHITENOISE_ROOT = _frontend_dist

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

TASKS = {
    "default": {
        "BACKEND": TASK_BACKEND,
    }
}

if TASK_BACKEND.startswith("django_tasks_redis."):
    queue_names = [q.strip() for q in os.getenv("TASK_QUEUE_NAMES", "default,billing").split(",") if q.strip()]
    TASKS["default"]["QUEUES"] = queue_names or []
    TASKS["default"]["OPTIONS"] = {
        "REDIS_URL": os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"),
        "REDIS_RESULT_TTL": _env_int("TASK_RESULT_TTL", 604800),
        "REDIS_CLAIM_TIMEOUT": _env_int("TASK_CLAIM_TIMEOUT", 300),
        "REDIS_BLOCK_TIMEOUT": _env_int("TASK_BLOCK_TIMEOUT", 5000),
    }

LOGIN_URL = "/admin/login"
LOGIN_REDIRECT_URL = "/admin/dashboard"
LOGOUT_REDIRECT_URL = "/admin/login"

# ── CORS 配置（生产环境默认关闭）────────────────────────────────────
if IS_PRODUCTION:
    CORS_ALLOW_ALL_ORIGINS = False
    cors_origins_str = os.getenv("CORS_ALLOWED_ORIGINS", "")
    CORS_ALLOWED_ORIGINS = [o.strip() for o in cors_origins_str.split(",") if o.strip()]
    if not CORS_ALLOWED_ORIGINS:
        import warnings

        warnings.warn(
            "CORS_ALLOWED_ORIGINS is empty in production. "
            "Set it to allow specific origins. Example: CORS_ALLOWED_ORIGINS=https://app.example.com",
            stacklevel=2,
        )
else:
    CORS_ALLOW_ALL_ORIGINS = _env_bool("CORS_ALLOW_ALL_ORIGINS", True)
    CORS_ALLOWED_ORIGINS = os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")

CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = (*default_headers,)
if not IS_PRODUCTION:
    CORS_ALLOW_HEADERS = (
        *CORS_ALLOW_HEADERS,
        "x-soloapi-entry-host",
    )

# ── 安全配置（生产环境严格配置）────────────────────────────────────────
if IS_PRODUCTION:
    # HTTPS/SSL 配置
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = _env_bool("SECURE_SSL_REDIRECT", True)

    # HSTS 配置
    SECURE_HSTS_SECONDS = _env_int("SECURE_HSTS_SECONDS", 31536000)  # 1 year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

    # 其他安全头
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_BROWSER_XSS_FILTER = True
    X_FRAME_OPTIONS = "DENY"
else:
    # 开发环境宽松配置
    CSRF_COOKIE_SECURE = False
    SESSION_COOKIE_SECURE = False
    SECURE_SSL_REDIRECT = False

GATEWAY_SETTINGS = {
    "app_name": os.getenv("APP_NAME", "SoloAPI"),
    "app_version": os.getenv("APP_VERSION", "0.1.0"),
    "require_auth": _env_bool("REQUIRE_AUTH", True),
    "provider_selection_mode": os.getenv("PROVIDER_SELECTION_MODE", "load_balance"),
    "provider_cache_enabled": _env_bool("PROVIDER_CACHE_ENABLED", True),
    "provider_cache_ttl": _env_int("PROVIDER_CACHE_TTL", 30),
    "failover_enabled": _env_bool("FAILOVER_ENABLED", True),
    "failover_max_attempts": _env_int("FAILOVER_MAX_ATTEMPTS", 3),
    "circuit_breaker_failure_threshold": _env_int("CIRCUIT_BREAKER_FAILURE_THRESHOLD", 5),
    "circuit_breaker_recovery_timeout": _env_int("CIRCUIT_BREAKER_RECOVERY_TIMEOUT", 60),
    "request_timeout": _env_int("REQUEST_TIMEOUT", 120),
    "stream_timeout": _env_int("STREAM_TIMEOUT", 300),
    "upstream_connect_timeout": _env_int("UPSTREAM_CONNECT_TIMEOUT", 10),
    "max_provider_attempts": _env_int("MAX_PROVIDER_ATTEMPTS", 4),
    "max_key_attempts_per_provider": _env_int("MAX_KEY_ATTEMPTS_PER_PROVIDER", 3),
    "log_level": os.getenv("LOG_LEVEL", "INFO"),
    "log_request_body": _env_bool("LOG_REQUEST_BODY", False),
    "backup_frequency": os.getenv("BACKUP_FREQUENCY", "weekly"),
}

GATEWAY_USE_PRODUCT_CONTEXT = _env_bool("GATEWAY_USE_PRODUCT_CONTEXT", True)
GATEWAY_PRODUCT_CONTEXT_STRICT = _env_bool("GATEWAY_PRODUCT_CONTEXT_STRICT", False)
BILLING_LEDGER_MODE = os.getenv("BILLING_LEDGER_MODE", "credit_primary").strip() or "credit_primary"
LEGACY_USER_BALANCE_SYNC = _env_bool("LEGACY_USER_BALANCE_SYNC", True)
PLATFORM_ADMIN_REQUIRE_SUPERUSER = _env_bool(
    "PLATFORM_ADMIN_REQUIRE_SUPERUSER",
    os.getenv("SOLOAPI_EDITION", "open_source").strip().lower() == "cloud",
)
