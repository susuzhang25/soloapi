import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "django-insecure-soloapi-change-me-in-production")

DEBUG = os.getenv("DEBUG", "true").lower() in ("true", "1", "yes")

ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "*").split(",")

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
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / os.getenv("DB_PATH", "data/api_gateway.db"),
    }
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

# Django 6.0 Background Tasks API
# ImmediateBackend: runs tasks synchronously in the calling thread (dev/test friendly).
# Switch to a queue-backed backend (e.g. django-tasks-scheduler) in production.
TASKS = {
    "default": {
        "BACKEND": "django.tasks.backends.immediate.ImmediateBackend",
    }
}

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/admin/dashboard/"
LOGOUT_REDIRECT_URL = "/login/"

GATEWAY_SETTINGS = {
    "app_name": os.getenv("APP_NAME", "SoloAPI"),
    "app_version": os.getenv("APP_VERSION", "0.1.0"),
    "require_auth": os.getenv("REQUIRE_AUTH", "false").lower() in ("true", "1"),
    "failover_enabled": os.getenv("FAILOVER_ENABLED", "true").lower() in ("true", "1"),
    "failover_max_attempts": int(os.getenv("FAILOVER_MAX_ATTEMPTS", "3")),
    "circuit_breaker_failure_threshold": int(os.getenv("CIRCUIT_BREAKER_FAILURE_THRESHOLD", "5")),
    "circuit_breaker_recovery_timeout": int(os.getenv("CIRCUIT_BREAKER_RECOVERY_TIMEOUT", "60")),
    "request_timeout": int(os.getenv("REQUEST_TIMEOUT", "120")),
    "stream_timeout": int(os.getenv("STREAM_TIMEOUT", "300")),
    "upstream_connect_timeout": int(os.getenv("UPSTREAM_CONNECT_TIMEOUT", "10")),
    "max_provider_attempts": int(os.getenv("MAX_PROVIDER_ATTEMPTS", "4")),
    "max_key_attempts_per_provider": int(os.getenv("MAX_KEY_ATTEMPTS_PER_PROVIDER", "3")),
    "log_level": os.getenv("LOG_LEVEL", "INFO"),
    "log_request_body": os.getenv("LOG_REQUEST_BODY", "false").lower() in ("true", "1"),
    "backup_frequency": os.getenv("BACKUP_FREQUENCY", "weekly"),
}
