"""Auth endpoints – login, register-admin, setup-status."""

import secrets

from django.contrib.auth import authenticate
from django.utils import timezone
from ninja.errors import HttpError

from gateway.models import User
from gateway.api import auth_api
from gateway.api.schemas import LoginIn, RegisterAdminIn, AuthOut
from gateway.api.deps import _store_token


# ═══════════════════════════════════════════════════════════════════════════════
# AUTH ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

@auth_api.get("/setup-status", tags=["Auth"])
def setup_status(request):
    needs_setup = not User.objects.filter(role="admin").exists()
    return {"needs_setup": needs_setup}


@auth_api.post("/login", response=AuthOut, tags=["Auth"])
def login(request, payload: LoginIn):
    user = authenticate(username=payload.username, password=payload.password)
    if not user:
        raise HttpError(401, "Invalid credentials")
    if user.status != "active":
        raise HttpError(403, "Account disabled")
    token = secrets.token_hex(32)
    _store_token(token, str(user.id))
    user.last_login_at = timezone.now()
    user.save(update_fields=["last_login_at"])
    return {"token": token, "role": user.role}


@auth_api.post("/register-admin", response=AuthOut, tags=["Auth"])
def register_admin(request, payload: RegisterAdminIn):
    if User.objects.filter(role="admin").exists():
        raise HttpError(400, "Admin already exists")
    if User.objects.filter(username=payload.username).exists():
        raise HttpError(400, "Username already taken")
    user = User.objects.create_user(
        username=payload.username,
        password=payload.password,
        display_name=payload.display_name or payload.username,
        role="admin",
    )
    token = secrets.token_hex(32)
    _store_token(token, str(user.id))
    user.last_login_at = timezone.now()
    user.save(update_fields=["last_login_at"])
    return {"token": token, "role": user.role}
