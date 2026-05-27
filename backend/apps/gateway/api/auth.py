"""Auth endpoints – login, register-admin, setup-status."""

import secrets

from django.contrib.auth import authenticate
from django.utils import timezone
from ninja.errors import HttpError

from gateway.api import auth_api
from gateway.api.deps import _store_token
from apps.users.models import User
from apps.users.schemas import AuthOut, LoginIn, RegisterAdminIn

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
        raise HttpError(401, "用户名或密码错误")
    if user.status != "active":
        raise HttpError(403, "账号已被停用")
    token = secrets.token_hex(32)
    _store_token(token, str(user.id))
    user.last_login_at = timezone.now()
    user.save(update_fields=["last_login_at"])
    return {"token": token, "role": user.role}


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
    token = secrets.token_hex(32)
    _store_token(token, str(user.id))
    user.last_login_at = timezone.now()
    user.save(update_fields=["last_login_at"])
    return {"token": token, "role": user.role}
