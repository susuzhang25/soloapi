#!/usr/bin/env bash
set -euo pipefail

# Staging model smoke test.
# Creates a short-lived user/API key with product context, exercises /v1/chat/completions,
# then disables the key and user before exiting.

DEPLOY_DIR="${DEPLOY_DIR:-/opt/soloapi-staging}"
APP_PORT="${APP_PORT:-20040}"
UV_BIN="${UV_BIN:-$(command -v uv || true)}"
STAGING_SMOKE_BASE_URL="${STAGING_SMOKE_BASE_URL:-http://127.0.0.1:$APP_PORT}"
STAGING_SMOKE_MODELS="${STAGING_SMOKE_MODELS:-}"
STAGING_SMOKE_SKIP_MODELS="${STAGING_SMOKE_SKIP_MODELS:-}"
STAGING_SMOKE_TIMEOUT="${STAGING_SMOKE_TIMEOUT:-120}"
STAGING_SMOKE_MAX_TOKENS="${STAGING_SMOKE_MAX_TOKENS:-16}"
STAGING_SMOKE_STRICT="${STAGING_SMOKE_STRICT:-true}"
STAGING_SMOKE_CREDIT_GRANT="${STAGING_SMOKE_CREDIT_GRANT:-100000.000000}"
STAGING_SMOKE_DAILY_LIMIT_USD="${STAGING_SMOKE_DAILY_LIMIT_USD:-1.0000}"
export STAGING_SMOKE_BASE_URL
export STAGING_SMOKE_MODELS
export STAGING_SMOKE_SKIP_MODELS
export STAGING_SMOKE_TIMEOUT
export STAGING_SMOKE_MAX_TOKENS
export STAGING_SMOKE_STRICT
export STAGING_SMOKE_CREDIT_GRANT
export STAGING_SMOKE_DAILY_LIMIT_USD

if [ -z "$UV_BIN" ]; then
  if [ -x "$HOME/.local/bin/uv" ]; then
    UV_BIN="$HOME/.local/bin/uv"
  else
    echo "ERROR: uv not found. Install uv first: curl -LsSf https://astral.sh/uv/install.sh | sh"
    exit 1
  fi
fi

cd "$DEPLOY_DIR/backend"

"$UV_BIN" run python - <<'PY'
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import time
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import django
from django.utils import timezone

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "soloapi.settings")
django.setup()

from apps.products.services import ProductInstallationService  # noqa: E402
from apps.users.models import User  # noqa: E402
from apps.wallet.ledger import CreditAccountLedgerService  # noqa: E402
from gateway.models import ApiKey  # noqa: E402


base_url = os.environ["STAGING_SMOKE_BASE_URL"].rstrip("/")
timeout = int(os.environ["STAGING_SMOKE_TIMEOUT"])
max_tokens = int(os.environ["STAGING_SMOKE_MAX_TOKENS"])
strict = os.environ["STAGING_SMOKE_STRICT"].lower() in {"true", "1", "yes", "on"}
credit_grant = Decimal(os.environ["STAGING_SMOKE_CREDIT_GRANT"])
daily_limit_usd = Decimal(os.environ["STAGING_SMOKE_DAILY_LIMIT_USD"])


def csv_set(value: str) -> set[str]:
    return {item.strip() for item in value.split(",") if item.strip()}


requested_models = csv_set(os.environ.get("STAGING_SMOKE_MODELS", ""))
skip_models = csv_set(os.environ.get("STAGING_SMOKE_SKIP_MODELS", ""))

username = f"stage_smoke_{int(time.time())}_{secrets.token_hex(4)}"
raw_key = f"sk-solo-smoke-{secrets.token_hex(24)}"
api_key: ApiKey | None = None
user: User | None = None


def http_json(method: str, path: str, body: dict | None = None) -> tuple[int, float, dict | list | None]:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(base_url + path, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", "Bearer " + raw_key)
    started = time.monotonic()
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return response.status, time.monotonic() - started, json.loads(raw) if raw else None
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else None
        except Exception:
            payload = {"raw": raw[:500]}
        return exc.code, time.monotonic() - started, payload
    except URLError as exc:
        return 0, time.monotonic() - started, {"error": {"type": "url_error", "message": str(exc)}}


def result_text(status: int, payload: dict | list | None) -> str:
    if status == 200 and isinstance(payload, dict):
        choice = (payload.get("choices") or [{}])[0]
        content = ((choice.get("message") or {}).get("content") or "").replace("\n", " ")[:120]
        usage = payload.get("usage") or {}
        return f"ok content={content!r} usage={usage}"
    if isinstance(payload, dict):
        error = payload.get("error") or payload
        if isinstance(error, dict):
            return f"error type={error.get('type')} message={str(error.get('message') or error)[:240]}"
    return f"error {str(payload)[:240]}"


failures: list[str] = []

try:
    user = User.objects.create_user(
        username=username,
        email=f"{username}@example.invalid",
        password=secrets.token_urlsafe(24),
        role="user",
        status="active",
        balance=credit_grant,
    )
    context = ProductInstallationService.bootstrap_account(user)
    credit_account = context.credit_account
    if credit_account.balance < credit_grant:
        CreditAccountLedgerService.apply_credit_change(
            credit_account_id=str(credit_account.pk),
            amount=credit_grant,
            reason="admin_adjustment",
            source_type="staging_smoke_test",
            source_id=username,
            idempotency_key=f"staging_smoke_credit:{username}",
            metadata={"purpose": "model smoke test"},
        )

    api_key = ApiKey.objects.create(
        name=f"staging smoke {timezone.now().isoformat()}",
        key_hash=hashlib.sha256(raw_key.encode()).hexdigest(),
        key_value="",
        key_prefix=raw_key[:16],
        user=user,
        account=user,
        legacy_user=user,
        created_by_account=user,
        workspace_product=context.workspace_product,
        product_user=context.product_user,
        daily_limit_usd=daily_limit_usd,
    )

    status, elapsed, payload = http_json("GET", "/v1/models")
    if status != 200 or not isinstance(payload, dict):
        print(f"ERROR: cannot list models status={status} seconds={elapsed:.2f} payload={payload}", flush=True)
        sys.exit(1)

    models = [item["id"] for item in payload.get("data", []) if item.get("id")]
    if requested_models:
        unknown = sorted(requested_models - set(models))
        if unknown:
            print(f"ERROR: requested smoke models are not exposed: {','.join(unknown)}", flush=True)
            sys.exit(1)
        models = [model for model in models if model in requested_models]
    models = [model for model in models if model not in skip_models]

    if not models:
        print("ERROR: no models selected for staging smoke test", flush=True)
        sys.exit(1)

    print("MODEL\tSTATUS\tSECONDS\tRESULT", flush=True)
    for model in models:
        body = {
            "model": model,
            "messages": [{"role": "user", "content": "Reply exactly: OK"}],
            "max_tokens": max_tokens,
            "stream": False,
        }
        status, elapsed, payload = http_json("POST", "/v1/chat/completions", body)
        print(f"{model}\t{status}\t{elapsed:.2f}\t{result_text(status, payload)}", flush=True)
        if status != 200:
            failures.append(model)

    if failures:
        print(f"SMOKE_FAILED models={','.join(failures)} strict={strict}", flush=True)
        if strict:
            sys.exit(1)

    print("SMOKE_PASSED", flush=True)
finally:
    if api_key is not None:
        api_key.is_active = False
        api_key.save(update_fields=["is_active"])
    if user is not None:
        user.status = "disabled"
        user.is_active = False
        user.save(update_fields=["status", "is_active", "updated_at"])
    print("CLEANUP\ttemp_api_key_inactive\ttemp_user_disabled", flush=True)
PY
