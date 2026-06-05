"""Auth endpoints – login, register-admin, setup-status."""

import base64
import json
import re
import secrets
from urllib.parse import quote, urlparse

import httpx
import jwt
from django.conf import settings as django_settings
from django.contrib.auth import authenticate
from django.http import HttpResponseRedirect
from django.utils import timezone
from gateway.api import auth_api
from gateway.api.deps import _store_token
from gateway.models import PlatformDomain
from jwt import PyJWKClient
from ninja.errors import HttpError

from apps.products.models import ProductDomain
from apps.payment.models import PaymentSettings
from apps.payment.schemas import (
    GithubLoginIn,
    GoogleLoginIn,
    PublicGithubLoginSettingsOut,
    PublicGoogleLoginSettingsOut,
)
from apps.products.services import ProductInstallationService
from apps.products.services import normalize_domain, product_login_config, resolve_product_domain_context
from apps.users.email_auth import (
    EMAIL_CODE_EXPIRES_MINUTES,
    create_verification_code,
    normalize_email,
    resend_configured,
    send_verification_email,
    verify_email_code,
)
from apps.users.models import User
from apps.users.schemas import (
    AuthOut,
    EmailCodeLoginIn,
    EmailCodeRequestIn,
    EmailCodeRequestOut,
    EmailRegisterIn,
    LoginIn,
    PublicEmailAuthSettingsOut,
    RegisterAdminIn,
)
from apps.workspaces.permissions import is_platform_admin

_google_jwk_client = PyJWKClient(
    uri="https://www.googleapis.com/oauth2/v3/certs",
    cache_jwk_set=True,
    lifespan=86400,
    timeout=10,
)

# ═══════════════════════════════════════════════════════════════════════════════
# AUTH ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@auth_api.get("/setup-status", tags=["Auth"])
def setup_status(request):
    needs_setup = not User.objects.filter(role="admin").exists()
    return {"needs_setup": needs_setup}


def _login_context(request):
    context = resolve_product_domain_context(request)
    if context.kind == "product" and context.workspace_product:
        product = context.workspace_product
        config = product_login_config(product)
        settings = PaymentSettings.load()
        google_client_ids = _google_client_ids(settings)
        domains = list(
            product.domains.filter(status="active").order_by("-is_primary", "domain").values_list("domain", flat=True)
        )
        return {
            "kind": "product",
            "host": context.host,
            "source": context.source,
            "workspace_product_id": str(product.pk),
            "workspace_id": str(product.workspace_id),
            "slug": product.product_definition.slug,
            "name": product.instance_name or product.product_definition.name,
            "description": product.product_definition.description,
            "domains": domains,
            "email_login_enabled": config["email_login_enabled"],
            "email_registration_enabled": config["email_registration_enabled"],
            "email_code_login_enabled": config["email_code_login_enabled"],
            "google": {
                "enabled": bool(
                    config["google"]["enabled"]
                    and settings.google_login_enabled
                    and settings.google_client_secret
                    and google_client_ids
                ),
                "client_id": google_client_ids[0] if google_client_ids else "",
            },
            "github": {
                "enabled": bool(
                    config["github"]["enabled"]
                    and settings.github_login_enabled
                    and settings.github_client_id
                    and settings.github_client_secret
                ),
                "client_id": settings.github_client_id if settings.github_client_id else "",
            },
        }
    return {
        "kind": "platform",
        "host": context.host,
        "source": context.source,
    }


def _request_origin(request) -> str:
    scheme = "https" if request.is_secure() else "http"
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip()
    if forwarded_proto in {"http", "https"}:
        scheme = forwarded_proto
    host = request.headers.get("x-soloapi-entry-host") or request.get_host()
    return f"{scheme}://{host}"


def _login_redirect_uri(request) -> str:
    return f"{_request_origin(request).rstrip('/')}/login"


def _platform_auth_origin(request) -> str:
    configured = getattr(django_settings, "PUBLIC_BASE_URL", "")
    return (configured or _request_origin(request)).rstrip("/")


def _google_callback_uri(request) -> str:
    return f"{_platform_auth_origin(request)}/auth/google-callback"


def _github_callback_uri(request) -> str:
    return f"{_platform_auth_origin(request)}/auth/github-callback"


def _product_workspace_from_request(request):
    context = resolve_product_domain_context(request)
    if context.kind == "product" and context.workspace_product:
        return context.workspace_product
    return None


def _ensure_not_platform_admin_on_product_domain(request, user: User) -> None:
    if _product_workspace_from_request(request) and is_platform_admin(user):
        raise HttpError(403, "管理员账号不能通过产品域名访问，请使用平台域名登录")


def _product_or_platform_login_settings(request) -> tuple[PaymentSettings, dict | None]:
    product = _product_workspace_from_request(request)
    if product:
        return PaymentSettings.load(), product_login_config(product)
    return PaymentSettings.load(), None


def _ensure_request_product_user(request, user: User, source: str = "self_signup") -> None:
    product = _product_workspace_from_request(request)
    if product and user.role == "user" and not user.is_staff and not user.is_superuser:
        ProductInstallationService.ensure_product_signup_context(
            workspace_product=product,
            account=user,
            source=source,
        )


@auth_api.get("/login-context", tags=["Auth"])
def login_context(request):
    return _login_context(request)


def _google_client_ids(settings: PaymentSettings | None = None) -> list[str]:
    settings = settings or PaymentSettings.load()
    return [item.strip() for item in re.split(r"[\s,;]+", settings.google_client_ids or "") if item.strip()]


def _encode_oauth_state(payload: dict) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_oauth_state(value: str) -> dict:
    try:
        padded = value + ("=" * (-len(value) % 4))
        decoded = base64.urlsafe_b64decode(padded.encode())
        data = json.loads(decoded.decode())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _allowed_oauth_return_uri(uri: str, request) -> str:
    parsed = urlparse((uri or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return _login_redirect_uri(request)
    if parsed.username or parsed.password or parsed.fragment:
        return _login_redirect_uri(request)
    if parsed.path not in {"/login", "/admin/login", "/user/login"}:
        return _login_redirect_uri(request)

    try:
        host = normalize_domain(parsed.netloc)
    except ValueError:
        return _login_redirect_uri(request)

    configured_host = ""
    configured = urlparse(_platform_auth_origin(request))
    if configured.netloc:
        try:
            configured_host = normalize_domain(configured.netloc)
        except ValueError:
            configured_host = ""
    request_host = ""
    try:
        request_host = normalize_domain(urlparse(_request_origin(request)).netloc)
    except ValueError:
        request_host = ""

    allowed = host in {configured_host, request_host}
    if not allowed and getattr(django_settings, "IS_DEVELOPMENT", False):
        allowed = host in {"localhost", "127.0.0.1"} or host.endswith(".localhost")
    if not allowed:
        allowed = PlatformDomain.objects.filter(domain=host, status="active").exists()
    if not allowed:
        allowed = ProductDomain.objects.filter(domain=host, status="active").exists()
    return uri if allowed else _login_redirect_uri(request)


def _issue_auth_token(user: User) -> dict:
    token = secrets.token_hex(32)
    _store_token(token, str(user.id))
    user.last_login_at = timezone.now()
    user.save(update_fields=["last_login_at"])
    return {"token": token, "role": user.role}


def _unique_username_from_email(email: str, prefix: str = "user") -> str:
    base = re.sub(r"[^A-Za-z0-9_@.+-]+", "-", email.split("@", 1)[0]).strip("-") or prefix
    username = base[:120]
    if not User.objects.filter(username=username).exists():
        return username
    suffix = secrets.token_hex(4)
    return f"{username[:111]}-{suffix}"


def _get_or_create_social_user(*, email: str, display_name: str, username_prefix: str) -> User:
    email = email.strip().lower()
    user = User.objects.filter(email__iexact=email).order_by("created_at").first()
    if not user:
        user = User(
            username=_unique_username_from_email(email, username_prefix),
            email=email,
            display_name=display_name or email.split("@", 1)[0],
            role="user",
            status="active",
        )
        user.set_unusable_password()
        user.save()
    elif display_name and not user.display_name:
        user.display_name = display_name
        user.save(update_fields=["display_name"])
    return user


def _decode_google_credential(credential: str, client_ids: list[str]) -> dict:
    latest_error = None
    signing_key = _google_jwk_client.get_signing_key_from_jwt(credential)
    for client_id in client_ids:
        try:
            return jwt.decode(
                jwt=credential,
                key=signing_key.key,
                algorithms=["RS256"],
                audience=client_id,
                issuer="https://accounts.google.com",
            )
        except Exception as exc:
            latest_error = exc
    raise HttpError(401, f"Invalid Google credential: {latest_error}")


def _github_primary_email(access_token: str) -> tuple[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {access_token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    user_response = httpx.get("https://api.github.com/user", headers=headers, timeout=10)
    user_response.raise_for_status()
    profile = user_response.json()
    display_name = str(profile.get("name") or profile.get("login") or "").strip()
    email = str(profile.get("email") or "").strip().lower()

    email_response = httpx.get("https://api.github.com/user/emails", headers=headers, timeout=10)
    email_response.raise_for_status()
    emails = email_response.json()
    if isinstance(emails, list):
        verified = [item for item in emails if item.get("verified") and item.get("email")]
        primary = next((item for item in verified if item.get("primary")), None)
        selected = primary or (verified[0] if verified else None)
        if selected:
            email = str(selected.get("email") or "").strip().lower()
    if not email:
        raise HttpError(401, "GitHub account does not expose a verified email")
    return email, display_name


@auth_api.post("/login", response=AuthOut, tags=["Auth"])
def login(request, payload: LoginIn):
    settings, product_settings = _product_or_platform_login_settings(request)
    email_login_enabled = product_settings["email_login_enabled"] if product_settings else settings.email_login_enabled
    if not email_login_enabled:
        raise HttpError(400, "Email login is not enabled")
    identifier = payload.username.strip()
    user_obj = User.objects.filter(email__iexact=identifier).first()
    if not user_obj and "@" not in identifier:
        user_obj = User.objects.filter(username=identifier).first()
    user = authenticate(username=user_obj.username if user_obj else identifier, password=payload.password)
    if not user:
        raise HttpError(401, "用户名或密码错误")
    if user.status != "active":
        raise HttpError(403, "账号已被停用")
    _ensure_not_platform_admin_on_product_domain(request, user)
    _ensure_request_product_user(request, user, source="self_signup")
    return _issue_auth_token(user)


@auth_api.get("/google-settings", response=PublicGoogleLoginSettingsOut, tags=["Auth"])
def google_settings(request):
    settings, product_settings = _product_or_platform_login_settings(request)
    client_ids = _google_client_ids(settings)
    redirect_uri = _google_callback_uri(request)
    if product_settings:
        return {
            "enabled": bool(
                product_settings["google"]["enabled"]
                and settings.google_login_enabled
                and settings.google_client_secret
                and client_ids
            ),
            "client_id": client_ids[0]
            if product_settings["google"]["enabled"]
            and settings.google_login_enabled
            and settings.google_client_secret
            and client_ids
            else "",
            "redirect_uri": redirect_uri,
        }
    return {
        "enabled": bool(settings.google_login_enabled and settings.google_client_secret and client_ids),
        "client_id": client_ids[0] if settings.google_login_enabled and settings.google_client_secret and client_ids else "",
        "redirect_uri": redirect_uri,
    }


@auth_api.get("/google-callback", tags=["Auth"])
def google_callback(request, code: str = "", state: str = "", error: str = ""):
    state_payload = _decode_oauth_state(state)
    return_uri = _allowed_oauth_return_uri(str(state_payload.get("return_uri") or ""), request)
    frontend_state = str(state_payload.get("state") or "")
    if error:
        return HttpResponseRedirect(f"{return_uri}#error={quote(error)}&state={quote(frontend_state)}")
    if not code or not frontend_state:
        return HttpResponseRedirect(f"{return_uri}#error=invalid_google_callback&state={quote(frontend_state)}")

    settings = PaymentSettings.load()
    client_ids = _google_client_ids(settings)
    if not settings.google_login_enabled or not client_ids or not settings.google_client_secret:
        return HttpResponseRedirect(f"{return_uri}#error=google_login_disabled&state={quote(frontend_state)}")

    try:
        token_response = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": client_ids[0],
                "client_secret": settings.google_client_secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": _google_callback_uri(request),
            },
            timeout=10,
        )
        token_response.raise_for_status()
        id_token = str(token_response.json().get("id_token") or "")
    except Exception:
        id_token = ""
    if not id_token:
        return HttpResponseRedirect(f"{return_uri}#error=google_token_exchange_failed&state={quote(frontend_state)}")
    return HttpResponseRedirect(f"{return_uri}#id_token={quote(id_token)}&state={quote(frontend_state)}")


@auth_api.get("/email-settings", response=PublicEmailAuthSettingsOut, tags=["Auth"])
def email_settings(request):
    settings, product_settings = _product_or_platform_login_settings(request)
    email_login_enabled = product_settings["email_login_enabled"] if product_settings else settings.email_login_enabled
    email_registration_enabled = (
        product_settings["email_registration_enabled"] if product_settings else settings.email_registration_enabled
    )
    email_code_login_enabled = (
        product_settings["email_code_login_enabled"] if product_settings else settings.email_code_login_enabled
    )
    return {
        "email_login_enabled": email_login_enabled,
        "email_registration_enabled": email_registration_enabled,
        "email_code_login_enabled": email_code_login_enabled,
        "smtp_configured": resend_configured(settings),
        "resend_configured": resend_configured(settings),
    }


@auth_api.get("/github-settings", response=PublicGithubLoginSettingsOut, tags=["Auth"])
def github_settings(request):
    settings, product_settings = _product_or_platform_login_settings(request)
    redirect_uri = _github_callback_uri(request)
    if product_settings:
        return {
            "enabled": bool(
                product_settings["github"]["enabled"]
                and settings.github_login_enabled
                and settings.github_client_id
                and settings.github_client_secret
            ),
            "client_id": settings.github_client_id if product_settings["github"]["enabled"] and settings.github_login_enabled else "",
            "redirect_uri": redirect_uri,
        }
    return {
        "enabled": bool(settings.github_login_enabled and settings.github_client_id and settings.github_client_secret),
        "client_id": settings.github_client_id if settings.github_login_enabled else "",
        "redirect_uri": redirect_uri,
    }


@auth_api.get("/github-callback", tags=["Auth"])
def github_callback(request, code: str = "", state: str = "", error: str = ""):
    state_payload = _decode_oauth_state(state)
    return_uri = _allowed_oauth_return_uri(str(state_payload.get("return_uri") or ""), request)
    frontend_state = str(state_payload.get("state") or "")
    sep = "&" if "?" in return_uri else "?"
    if error:
        return HttpResponseRedirect(f"{return_uri}{sep}error={quote(error)}&state={quote(frontend_state)}")
    if not code or not frontend_state:
        return HttpResponseRedirect(
            f"{return_uri}{sep}error=invalid_github_callback&state={quote(frontend_state)}"
        )
    return HttpResponseRedirect(f"{return_uri}{sep}code={quote(code)}&state={quote(frontend_state)}")


@auth_api.post("/email-code", response=EmailCodeRequestOut, tags=["Auth"])
def send_email_code(request, payload: EmailCodeRequestIn):
    settings, product_settings = _product_or_platform_login_settings(request)
    login_info = _login_context(request)
    product_name = str(login_info.get("name") or "SoloAPI").strip() or "SoloAPI"
    email = normalize_email(payload.email)
    purpose = (payload.purpose or "register").strip().lower()
    if purpose not in {"register", "login"}:
        raise HttpError(400, "Unsupported email verification purpose")
    registration_enabled = product_settings["email_registration_enabled"] if product_settings else settings.email_registration_enabled
    code_login_enabled = product_settings["email_code_login_enabled"] if product_settings else settings.email_code_login_enabled
    if purpose == "register" and not registration_enabled:
        raise HttpError(400, "Email registration is not enabled")
    if purpose == "login" and not code_login_enabled:
        raise HttpError(400, "Email code login is not enabled")
    if not resend_configured(settings):
        raise HttpError(400, "Resend email provider is not configured")
    existing_user = User.objects.filter(email__iexact=email).first()
    if purpose == "register" and existing_user:
        raise HttpError(400, "Email already exists")
    record, code = create_verification_code(email, purpose)
    try:
        send_verification_email(
            email,
            purpose,
            code,
            settings,
            product_name=product_name,
            expires_minutes=EMAIL_CODE_EXPIRES_MINUTES,
        )
    except Exception as exc:
        record.delete()
        raise HttpError(400, f"Failed to send verification email: {exc}") from exc
    return {
        "sent": True,
        "detail": "Verification code sent",
        "expires_in": max(0, int((record.expires_at - timezone.now()).total_seconds())),
        "expires_at": int(record.expires_at.timestamp()),
        "product_name": product_name,
    }


@auth_api.post("/email-register", response=AuthOut, tags=["Auth"])
def email_register(request, payload: EmailRegisterIn):
    settings, product_settings = _product_or_platform_login_settings(request)
    if not product_settings:
        raise HttpError(400, "Email registration must use a product login domain")
    if not product_settings["email_registration_enabled"]:
        raise HttpError(400, "Email registration is not enabled")
    email = normalize_email(payload.email)
    if User.objects.filter(email__iexact=email).exists():
        raise HttpError(400, "Email already exists")
    try:
        verify_email_code(email, "register", payload.code)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    user = User.objects.create_user(
        username=_unique_username_from_email(email, "user"),
        email=email,
        password=payload.password,
        display_name=payload.display_name or email.split("@", 1)[0],
        role="user",
    )
    _ensure_request_product_user(request, user, source="self_signup")
    return _issue_auth_token(user)


@auth_api.post("/email-login", response=AuthOut, tags=["Auth"])
def email_code_login(request, payload: EmailCodeLoginIn):
    settings, product_settings = _product_or_platform_login_settings(request)
    code_login_enabled = product_settings["email_code_login_enabled"] if product_settings else settings.email_code_login_enabled
    if not code_login_enabled:
        raise HttpError(400, "Email code login is not enabled")
    email = normalize_email(payload.email)
    user = User.objects.filter(email__iexact=email).first()
    try:
        verify_email_code(email, "login", payload.code)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    if not user:
        user = User(
            username=_unique_username_from_email(email, "email-user"),
            email=email,
            display_name=email.split("@", 1)[0],
            role="user",
            status="active",
        )
        user.set_unusable_password()
        user.save()
    if user.status != "active":
        raise HttpError(403, "Account is disabled")
    _ensure_not_platform_admin_on_product_domain(request, user)
    _ensure_request_product_user(request, user, source="self_signup")
    return _issue_auth_token(user)


@auth_api.post("/google-login", response=AuthOut, tags=["Auth"])
def google_login(request, payload: GoogleLoginIn):
    settings, product_settings = _product_or_platform_login_settings(request)
    client_ids = _google_client_ids(settings)
    if product_settings:
        if not product_settings["google"]["enabled"]:
            raise HttpError(400, "Google login is not enabled")
    if not client_ids or not settings.google_login_enabled or not settings.google_client_secret:
        raise HttpError(400, "Google login is not enabled")
    claims = _decode_google_credential(payload.credential, client_ids)
    email = str(claims.get("email") or "").strip().lower()
    if not email:
        raise HttpError(401, "Google credential does not contain an email")
    if claims.get("email_verified") is False:
        raise HttpError(401, "Google email is not verified")

    user = _get_or_create_social_user(
        email=email,
        display_name=str(claims.get("name") or email.split("@", 1)[0]),
        username_prefix="google-user",
    )

    if user.status != "active":
        raise HttpError(403, "Account is disabled")
    _ensure_not_platform_admin_on_product_domain(request, user)
    _ensure_request_product_user(request, user, source="self_signup")
    return _issue_auth_token(user)


@auth_api.post("/github-login", response=AuthOut, tags=["Auth"])
def github_login(request, payload: GithubLoginIn):
    settings, product_settings = _product_or_platform_login_settings(request)
    if product_settings:
        github_enabled = bool(
            product_settings["github"]["enabled"]
            and settings.github_login_enabled
            and settings.github_client_id
            and settings.github_client_secret
        )
    else:
        github_enabled = bool(settings.github_login_enabled and settings.github_client_id and settings.github_client_secret)
    if not github_enabled:
        raise HttpError(400, "GitHub login is not enabled")
    try:
        token_data = {
            "client_id": settings.github_client_id,
            "client_secret": settings.github_client_secret,
            "code": payload.code,
        }
        redirect_uri = (payload.redirect_uri or "").strip()
        if redirect_uri:
            token_data["redirect_uri"] = redirect_uri
        token_response = httpx.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data=token_data,
            timeout=10,
        )
        token_response.raise_for_status()
        token_payload = token_response.json()
        access_token = str(token_payload.get("access_token") or "")
    except httpx.HTTPError as exc:
        raise HttpError(401, "GitHub token exchange failed") from exc
    if not access_token:
        raise HttpError(401, "GitHub token exchange failed")
    try:
        email, display_name = _github_primary_email(access_token)
    except httpx.HTTPError as exc:
        raise HttpError(401, "GitHub profile fetch failed") from exc
    user = _get_or_create_social_user(email=email, display_name=display_name, username_prefix="github-user")
    if user.status != "active":
        raise HttpError(403, "Account is disabled")
    _ensure_not_platform_admin_on_product_domain(request, user)
    _ensure_request_product_user(request, user, source="self_signup")
    return _issue_auth_token(user)


@auth_api.post("/register-admin", response=AuthOut, tags=["Auth"])
def register_admin(request, payload: RegisterAdminIn):
    if _product_workspace_from_request(request):
        raise HttpError(403, "管理员账号不能通过产品域名访问，请使用平台域名登录")
    email = (payload.email or payload.username).strip().lower()
    if "@" not in email:
        email = ""
    username = payload.username.strip() or _unique_username_from_email(email, "admin")
    if User.objects.filter(role="admin").exists():
        raise HttpError(400, "管理员已存在，请直接登录")
    if User.objects.filter(username=username).exists():
        raise HttpError(400, "用户名已被占用")
    if email and User.objects.filter(email__iexact=email).exists():
        raise HttpError(400, "Email already exists")
    user = User.objects.create_user(
        username=username,
        email=email,
        password=payload.password,
        display_name=payload.display_name or username,
        role="admin",
    )
    ProductInstallationService.bootstrap_account(user)
    return _issue_auth_token(user)
