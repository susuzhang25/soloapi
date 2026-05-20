"""
IP-based language auto-detection middleware.

On first visit (no language cookie), detects the visitor's country from their IP
using MaxMind GeoLite2 if available, then sets the Django language cookie so the
page renders in the best matching language.

Falls back gracefully to the browser's Accept-Language header (handled by Django's
built-in LocaleMiddleware) when GeoIP is not configured.

Setup (optional, for real IP-to-country lookup):
  1. Create a free MaxMind account: https://dev.maxmind.com/geoip/geolite2-free-geolocation-data
  2. Download GeoLite2-Country.mmdb
  3. Place it in  <project_root>/geoip/GeoLite2-Country.mmdb
  4. Add to settings.py:  GEOIP_PATH = BASE_DIR / "geoip"
  5. pip install geoip2
"""
import logging
import uuid

from django.conf import settings

logger = logging.getLogger(__name__)


class RequestTraceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming_trace = (
            request.headers.get("X-Trace-ID", "")
            or request.META.get("HTTP_X_TRACE_ID", "")
        ).strip()
        request.trace_id = incoming_trace or uuid.uuid4().hex

        response = self.get_response(request)
        response["X-Trace-ID"] = request.trace_id
        return response

# ISO 3166-1 alpha-2 country code → Django language code
# Only countries/regions with a non-English preference are listed.
# Unlisted countries default to Accept-Language / LANGUAGE_CODE.
COUNTRY_TO_LANGUAGE: dict[str, str] = {
    # Simplified Chinese
    "CN": "zh-hans",
    "MO": "zh-hans",
    # Japanese
    "JP": "ja",
    # French-speaking
    "FR": "fr",
    "BE": "fr",
    "CH": "fr",  # Switzerland (majority French-speaking regions get fr; adjust if needed)
    "LU": "fr",
    "MC": "fr",
    "DZ": "fr",
    "MA": "fr",
    "TN": "fr",
    "SN": "fr",
    "CI": "fr",
    "CM": "fr",
    "CD": "fr",
    "MG": "fr",
    "MU": "fr",
    "RW": "fr",
}

# Private / non-routable IP prefixes — skip GeoIP lookup for these
_PRIVATE_PREFIXES = (
    "127.", "10.", "192.168.",
    "172.16.", "172.17.", "172.18.", "172.19.", "172.20.",
    "172.21.", "172.22.", "172.23.", "172.24.", "172.25.",
    "172.26.", "172.27.", "172.28.", "172.29.", "172.30.", "172.31.",
    "::1", "fd",
)


class IPLanguageMiddleware:
    """
    Detects the visitor's preferred language from their IP address and sets the
    Django language cookie so subsequent middleware (LocaleMiddleware) honours it.

    This middleware must be placed **after** SessionMiddleware and **before**
    LocaleMiddleware in MIDDLEWARE:

        "django.contrib.sessions.middleware.SessionMiddleware",
        "soloapi.middleware.IPLanguageMiddleware",   ← here
        "django.middleware.locale.LocaleMiddleware",
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self._geoip = None
        self._geoip_checked = False

    # ------------------------------------------------------------------
    # GeoIP2 (lazy init)
    # ------------------------------------------------------------------

    @property
    def geoip(self):
        """Lazily initialise GeoIP2. Returns None if unavailable."""
        if not self._geoip_checked:
            self._geoip_checked = True
            geoip_path = getattr(settings, "GEOIP_PATH", None)
            if geoip_path:
                try:
                    from django.contrib.gis.geoip2 import GeoIP2  # noqa: PLC0415

                    self._geoip = GeoIP2()
                    logger.info("IPLanguageMiddleware: GeoIP2 loaded from %s", geoip_path)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("IPLanguageMiddleware: GeoIP2 not available — %s", exc)
        return self._geoip

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def get_client_ip(request) -> str:
        """Return the real client IP, respecting X-Forwarded-For."""
        xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if xff:
            return xff.split(",")[0].strip()
        return request.META.get("REMOTE_ADDR", "")

    @staticmethod
    def _is_private(ip: str) -> bool:
        return not ip or any(ip.startswith(p) for p in _PRIVATE_PREFIXES)

    def _country_from_ip(self, ip: str) -> str | None:
        if self._is_private(ip) or not self.geoip:
            return None
        try:
            return self.geoip.country_code(ip)
        except Exception:  # noqa: BLE001
            return None

    def _language_for_ip(self, ip: str) -> str | None:
        country = self._country_from_ip(ip)
        if not country:
            return None
        lang = COUNTRY_TO_LANGUAGE.get(country.upper())
        if not lang:
            return None
        supported = {code for code, _ in getattr(settings, "LANGUAGES", [("en", "English")])}
        return lang if lang in supported else None

    # ------------------------------------------------------------------
    # Middleware entry point
    # ------------------------------------------------------------------

    def __call__(self, request):
        cookie_name = settings.LANGUAGE_COOKIE_NAME  # default: "django_language"

        injected_lang: str | None = None

        # Only detect on first visit (no existing language preference cookie)
        if cookie_name not in request.COOKIES:
            ip = self.get_client_ip(request)
            lang = self._language_for_ip(ip)
            if lang:
                injected_lang = lang
                # Mutate request.COOKIES so LocaleMiddleware reads the value
                # (request.COOKIES is a plain dict in Django — it IS mutable)
                request.COOKIES[cookie_name] = lang
                logger.debug(
                    "IPLanguageMiddleware: detected %s from IP %s → lang=%s",
                    self._country_from_ip(ip), ip, lang,
                )

        response = self.get_response(request)

        # Persist the detected language as a long-lived cookie so future
        # requests use it without re-running the GeoIP lookup.
        if injected_lang and cookie_name not in response.cookies:
            response.set_cookie(
                cookie_name,
                injected_lang,
                max_age=365 * 24 * 60 * 60,  # 1 year
                path="/",
                samesite="Lax",
            )

        return response
