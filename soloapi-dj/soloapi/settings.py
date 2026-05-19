import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in ("true", "1", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _build_postgres_config(parsed_url=None) -> dict:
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
            "CONN_MAX_AGE": _env_int("DB_CONN_MAX_AGE", 60),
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
        "CONN_MAX_AGE": _env_int("DB_CONN_MAX_AGE", 60),
        "OPTIONS": options,
    }


def _build_sqlite_config() -> dict:
    return {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / os.getenv("DB_PATH", "data/api_gateway.db"),
        "OPTIONS": {
            "timeout": _env_int("SQLITE_TIMEOUT", 20),
        },
    }


def _build_database_config() -> dict:
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url:
        parsed = urlparse(database_url)
        scheme = parsed.scheme.split("+", 1)[0].lower()
        if scheme in {"postgres", "postgresql", "psql"}:
            return _build_postgres_config(parsed)
        if scheme == "sqlite":
            return {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": BASE_DIR / unquote(parsed.path.lstrip("/")),
                "OPTIONS": {
                    "timeout": _env_int("SQLITE_TIMEOUT", 20),
                },
            }

    db_engine = os.getenv("DB_ENGINE", "sqlite").strip().lower()
    if db_engine in {"postgres", "postgresql"}:
        return _build_postgres_config()
    return _build_sqlite_config()

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "django-insecure-soloapi-change-me-in-production")

DEBUG = _env_bool("DEBUG", True)

ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "*").split(",")

SQLITE_ENABLE_WAL = _env_bool("SQLITE_ENABLE_WAL", True)
SQLITE_BUSY_TIMEOUT_MS = _env_int("SQLITE_BUSY_TIMEOUT_MS", 5000)

HTTPX_MAX_CONNECTIONS = _env_int("HTTPX_MAX_CONNECTIONS", 200)
HTTPX_MAX_KEEPALIVE_CONNECTIONS = _env_int("HTTPX_MAX_KEEPALIVE_CONNECTIONS", 100)
HTTPX_KEEPALIVE_EXPIRY = _env_int("HTTPX_KEEPALIVE_EXPIRY", 30)

TASK_BACKEND = os.getenv(
    "TASK_BACKEND",
    "django_tasks_redis.RedisTaskBackend" if os.getenv("REDIS_URL") else "django.tasks.backends.immediate.ImmediateBackend",
)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_htmx",
    "django_extensions",
    "gateway",
]

if TASK_BACKEND.startswith("django_tasks_redis."):
    INSTALLED_APPS.append("django_tasks_redis")

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "soloapi.middleware.IPLanguageMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]


ROOT_URLCONF = "soloapi.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.i18n",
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

AUTH_USER_MODEL = "gateway.User"

LANGUAGE_CODE = "en"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

LANGUAGES = [
    ("en", "English"),
    ("zh-hans", "简体中文"),
    ("ja", "日本語"),
    ("fr", "Français"),
]

LOCALE_PATHS = [BASE_DIR / "locale"]

# Path to MaxMind GeoLite2-Country.mmdb directory (optional).
# When set, IPLanguageMiddleware will auto-detect the visitor's language from IP.
# Download: https://dev.maxmind.com/geoip/geolite2-free-geolocation-data
import os as _os
GEOIP_PATH = _os.getenv("GEOIP_PATH", "") or None

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "collected_static"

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

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/admin/dashboard/"
LOGOUT_REDIRECT_URL = "/login/"

GATEWAY_SETTINGS = {
    "app_name": os.getenv("APP_NAME", "SoloAPI"),
    "app_version": os.getenv("APP_VERSION", "0.1.0"),
    "require_auth": _env_bool("REQUIRE_AUTH", False),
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
