"""Auth endpoints – login, register-admin, setup-status."""

import re
import secrets

import httpx
import jwt
from django.contrib.auth import authenticate
from django.utils import timezone
from gateway.api import auth_api
from gateway.api.deps import _store_token
from jwt import PyJWKClient
from ninja.errors import HttpError

from apps.payment.models import PaymentSettings
from apps.payment.schemas import (
    GithubLoginIn,
    GoogleLoginIn,
    PublicGithubLoginSettingsOut,
    PublicGoogleLoginSettingsOut,
)
from apps.products.services import ProductInstallationService
from apps.users.email_auth import (
    create_verification_code,
    normalize_email,
    send_verification_email,
    smtp_configured,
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


def _google_client_ids(settings: PaymentSettings | None = None) -> list[str]:
    settings = settings or PaymentSettings.load()
    return [item.strip() for item in re.split(r"[\s,;]+", settings.google_client_ids or "") if item.strip()]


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
        ProductInstallationService.bootstrap_account(user)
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
    settings = PaymentSettings.load()
    if not settings.email_login_enabled:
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
    return _issue_auth_token(user)


@auth_api.get("/google-settings", response=PublicGoogleLoginSettingsOut, tags=["Auth"])
def google_settings(request):
    settings = PaymentSettings.load()
    client_ids = _google_client_ids(settings)
    return {
        "enabled": bool(settings.google_login_enabled and client_ids),
        "client_id": client_ids[0] if settings.google_login_enabled and client_ids else "",
    }


@auth_api.get("/email-settings", response=PublicEmailAuthSettingsOut, tags=["Auth"])
def email_settings(request):
    settings = PaymentSettings.load()
    return {
        "email_login_enabled": settings.email_login_enabled,
        "email_registration_enabled": settings.email_registration_enabled,
        "email_code_login_enabled": settings.email_code_login_enabled,
        "smtp_configured": smtp_configured(settings),
    }


@auth_api.get("/github-settings", response=PublicGithubLoginSettingsOut, tags=["Auth"])
def github_settings(request):
    settings = PaymentSettings.load()
    return {
        "enabled": bool(settings.github_login_enabled and settings.github_client_id and settings.github_client_secret),
        "client_id": settings.github_client_id if settings.github_login_enabled else "",
    }


@auth_api.post("/email-code", response=EmailCodeRequestOut, tags=["Auth"])
def send_email_code(request, payload: EmailCodeRequestIn):
    settings = PaymentSettings.load()
    email = normalize_email(payload.email)
    purpose = (payload.purpose or "register").strip().lower()
    if purpose not in {"register", "login"}:
        raise HttpError(400, "Unsupported email verification purpose")
    if purpose == "register" and not settings.email_registration_enabled:
        raise HttpError(400, "Email registration is not enabled")
    if purpose == "login" and not settings.email_code_login_enabled:
        raise HttpError(400, "Email code login is not enabled")
    if not smtp_configured(settings):
        raise HttpError(400, "SMTP email provider is not configured")
    existing_user = User.objects.filter(email__iexact=email).first()
    if purpose == "register" and existing_user:
        raise HttpError(400, "Email already exists")
    if purpose == "login" and not existing_user:
        raise HttpError(400, "Email account does not exist")
    record, code = create_verification_code(email, purpose)
    try:
        send_verification_email(email, purpose, code, settings)
    except Exception as exc:
        record.delete()
        raise HttpError(400, f"Failed to send verification email: {exc}") from exc
    return {"sent": True, "detail": "Verification code sent"}


@auth_api.post("/email-register", response=AuthOut, tags=["Auth"])
def email_register(request, payload: EmailRegisterIn):
    settings = PaymentSettings.load()
    if not settings.email_registration_enabled:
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
    ProductInstallationService.bootstrap_account(user)
    return _issue_auth_token(user)


@auth_api.post("/email-login", response=AuthOut, tags=["Auth"])
def email_code_login(request, payload: EmailCodeLoginIn):
    settings = PaymentSettings.load()
    if not settings.email_code_login_enabled:
        raise HttpError(400, "Email code login is not enabled")
    email = normalize_email(payload.email)
    user = User.objects.filter(email__iexact=email).first()
    if not user:
        raise HttpError(401, "Email account does not exist")
    try:
        verify_email_code(email, "login", payload.code)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    if user.status != "active":
        raise HttpError(403, "Account is disabled")
    ProductInstallationService.bootstrap_account(user)
    return _issue_auth_token(user)


@auth_api.post("/google-login", response=AuthOut, tags=["Auth"])
def google_login(request, payload: GoogleLoginIn):
    settings = PaymentSettings.load()
    client_ids = _google_client_ids(settings)
    if not settings.google_login_enabled or not client_ids:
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
    ProductInstallationService.bootstrap_account(user)
    return _issue_auth_token(user)


@auth_api.post("/github-login", response=AuthOut, tags=["Auth"])
def github_login(request, payload: GithubLoginIn):
    settings = PaymentSettings.load()
    if not (settings.github_login_enabled and settings.github_client_id and settings.github_client_secret):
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
    ProductInstallationService.bootstrap_account(user)
    return _issue_auth_token(user)


@auth_api.post("/register-admin", response=AuthOut, tags=["Auth"])
def register_admin(request, payload: RegisterAdminIn):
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
