"""Auth endpoints – login, register-admin, setup-status."""

import re
import secrets

import jwt
from django.contrib.auth import authenticate
from django.utils import timezone
from gateway.api import auth_api
from gateway.api.deps import _store_token
from jwt import PyJWKClient
from ninja.errors import HttpError

from apps.payment.models import PaymentSettings
from apps.payment.schemas import GoogleLoginIn, PublicGoogleLoginSettingsOut
from apps.products.services import ProductInstallationService
from apps.users.models import User
from apps.users.schemas import AuthOut, LoginIn, RegisterAdminIn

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


def _unique_google_username(email: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_@.+-]+", "-", email.split("@", 1)[0]).strip("-") or "google-user"
    username = base[:120]
    if not User.objects.filter(username=username).exists():
        return username
    suffix = secrets.token_hex(4)
    return f"{username[:111]}-{suffix}"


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


@auth_api.post("/login", response=AuthOut, tags=["Auth"])
def login(request, payload: LoginIn):
    user = authenticate(username=payload.username, password=payload.password)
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

    user = User.objects.filter(email__iexact=email).order_by("created_at").first()
    if not user:
        user = User(
            username=_unique_google_username(email),
            email=email,
            display_name=str(claims.get("name") or email.split("@", 1)[0]),
            role="user",
            status="active",
        )
        user.set_unusable_password()
        user.save()
        ProductInstallationService.bootstrap_account(user)
    else:
        update_fields = []
        name = str(claims.get("name") or "").strip()
        if name and not user.display_name:
            user.display_name = name
            update_fields.append("display_name")
        if update_fields:
            user.save(update_fields=update_fields)

    if user.status != "active":
        raise HttpError(403, "Account is disabled")
    ProductInstallationService.bootstrap_account(user)
    return _issue_auth_token(user)


@auth_api.post("/register-admin", response=AuthOut, tags=["Auth"])
def register_admin(request, payload: RegisterAdminIn):
    if User.objects.filter(role="admin").exists():
        raise HttpError(400, "管理员已存在，请直接登录")
    if User.objects.filter(username=payload.username).exists():
        raise HttpError(400, "用户名已被占用")
    user = User.objects.create_user(
        username=payload.username,
        password=payload.password,
        display_name=payload.display_name or payload.username,
        role="admin",
    )
    ProductInstallationService.bootstrap_account(user)
    return _issue_auth_token(user)
