import gzip
import io
import os
import shutil
from pathlib import Path

from asgiref.sync import async_to_sync
from django.contrib.auth.decorators import login_required
from django.core import management
from django.shortcuts import redirect, render
from django.http import HttpResponse, FileResponse, JsonResponse
from django.views.decorators.http import require_POST
from django.conf import settings
from django.utils.translation import gettext as __, gettext_lazy as _

from gateway.models import User


_RUNTIME_SETTING_SECTIONS = [
    {
        "title": _("Provider Selection"),
        "description": _("Control candidate provider selection and cache behavior."),
        "settings": [
            {
                "env_name": "PROVIDER_SELECTION_MODE",
                "setting_key": "provider_selection_mode",
                "target": "gateway",
                "type": "choice",
                "label": _("Provider selection mode"),
                "help": _("Choose whether requests are distributed by weight or always prefer the top-ranked provider first."),
                "options": [
                    ("load_balance", _("Load balance")),
                    ("performance_priority", _("Performance priority")),
                ],
            },
            {
                "env_name": "PROVIDER_CACHE_ENABLED",
                "setting_key": "provider_cache_enabled",
                "target": "gateway",
                "type": "bool",
                "label": _("Enable provider cache"),
                "help": _("Cache model -> provider candidate lists in memory."),
            },
            {
                "env_name": "PROVIDER_CACHE_TTL",
                "setting_key": "provider_cache_ttl",
                "target": "gateway",
                "type": "int",
                "min": 0,
                "label": _("Provider cache TTL"),
                "help": _("How long candidate providers stay cached, in seconds."),
                "suffix": _("seconds"),
            },
            {
                "env_name": "MAX_PROVIDER_ATTEMPTS",
                "setting_key": "max_provider_attempts",
                "target": "gateway",
                "type": "int",
                "min": 1,
                "label": _("Max provider attempts"),
                "help": _("Maximum providers to try before failing a request."),
            },
            {
                "env_name": "MAX_KEY_ATTEMPTS_PER_PROVIDER",
                "setting_key": "max_key_attempts_per_provider",
                "target": "gateway",
                "type": "int",
                "min": 1,
                "label": _("Max key attempts per provider"),
                "help": _("How many provider keys may be retried before moving on."),
            },
            {
                "env_name": "FAILOVER_ENABLED",
                "setting_key": "failover_enabled",
                "target": "gateway",
                "type": "bool",
                "label": _("Enable failover"),
                "help": _("Allow requests to continue on the next provider when one fails."),
            },
            {
                "env_name": "FAILOVER_MAX_ATTEMPTS",
                "setting_key": "failover_max_attempts",
                "target": "gateway",
                "type": "int",
                "min": 1,
                "label": _("Failover max attempts"),
                "help": _("Maximum provider-level failover attempts."),
            },
        ],
    },
    {
        "title": _("Gateway Runtime"),
        "description": _("Request and logging behavior loaded from .env and hot-applied in process."),
        "settings": [
            {
                "env_name": "REQUEST_TIMEOUT",
                "setting_key": "request_timeout",
                "target": "gateway",
                "type": "int",
                "min": 1,
                "label": _("Request timeout"),
                "help": _("Non-streaming upstream timeout in seconds."),
                "suffix": _("seconds"),
            },
            {
                "env_name": "STREAM_TIMEOUT",
                "setting_key": "stream_timeout",
                "target": "gateway",
                "type": "int",
                "min": 1,
                "label": _("Stream timeout"),
                "help": _("Streaming upstream timeout in seconds."),
                "suffix": _("seconds"),
            },
            {
                "env_name": "UPSTREAM_CONNECT_TIMEOUT",
                "setting_key": "upstream_connect_timeout",
                "target": "gateway",
                "type": "int",
                "min": 1,
                "label": _("Connect timeout"),
                "help": _("Upstream TCP connect timeout in seconds."),
                "suffix": _("seconds"),
            },
            {
                "env_name": "LOG_REQUEST_BODY",
                "setting_key": "log_request_body",
                "target": "gateway",
                "type": "bool",
                "label": _("Log request body"),
                "help": _("Enable only when you accept the privacy and storage cost."),
            },
            {
                "env_name": "BACKUP_FREQUENCY",
                "setting_key": "backup_frequency",
                "target": "gateway",
                "type": "choice",
                "label": _("Backup frequency"),
                "help": _("Display and policy hint for operations."),
                "options": [
                    ("daily", _("Daily")),
                    ("weekly", _("Weekly")),
                    ("monthly", _("Monthly")),
                ],
            },
        ],
    },
    {
        "title": _("HTTP Client Pools"),
        "description": _("Shared httpx pool settings. Saving here will recreate clients with the new limits."),
        "settings": [
            {
                "env_name": "HTTPX_MAX_CONNECTIONS",
                "setting_key": "HTTPX_MAX_CONNECTIONS",
                "target": "django",
                "type": "int",
                "min": 1,
                "label": _("Max connections"),
                "help": _("Global connection cap for shared upstream clients."),
            },
            {
                "env_name": "HTTPX_MAX_KEEPALIVE_CONNECTIONS",
                "setting_key": "HTTPX_MAX_KEEPALIVE_CONNECTIONS",
                "target": "django",
                "type": "int",
                "min": 0,
                "label": _("Max keepalive connections"),
                "help": _("Reusable idle upstream connections kept in pool."),
            },
            {
                "env_name": "HTTPX_KEEPALIVE_EXPIRY",
                "setting_key": "HTTPX_KEEPALIVE_EXPIRY",
                "target": "django",
                "type": "int",
                "min": 0,
                "label": _("Keepalive expiry"),
                "help": _("Idle connection expiry in seconds."),
                "suffix": _("seconds"),
            },
        ],
    },
]


def _normalize_settings_tab(tab: str | None) -> str:
    return tab if tab in {"runtime", "backup"} else "runtime"


def _env_file_path() -> Path:
    return Path(settings.BASE_DIR) / ".env"


def _get_runtime_setting_value(spec: dict):
    if spec["target"] == "gateway":
        return settings.GATEWAY_SETTINGS.get(spec["setting_key"])
    return getattr(settings, spec["setting_key"])


def _build_runtime_sections() -> list[dict]:
    sections = []
    for section in _RUNTIME_SETTING_SECTIONS:
        rendered_settings = []
        for spec in section["settings"]:
            rendered_settings.append({
                **spec,
                "value": _get_runtime_setting_value(spec),
            })
        sections.append({
            "title": section["title"],
            "description": section["description"],
            "settings": rendered_settings,
        })
    return sections


def _coerce_runtime_setting(spec: dict, raw_value: str) -> tuple[object, str]:
    if spec["type"] == "bool":
        parsed = str(raw_value).lower() in {"true", "1", "yes", "on"}
        return parsed, "true" if parsed else "false"

    if spec["type"] == "int":
        try:
            parsed = int(str(raw_value).strip())
        except ValueError as exc:
            raise ValueError(f"{spec['label']} must be an integer.") from exc
        minimum = spec.get("min")
        if minimum is not None and parsed < minimum:
            raise ValueError(f"{spec['label']} must be >= {minimum}.")
        return parsed, str(parsed)

    if spec["type"] == "choice":
        allowed = {value for value, _label in spec.get("options", [])}
        if raw_value not in allowed:
            raise ValueError(f"{spec['label']} has an invalid value.")
        return raw_value, raw_value

    value = str(raw_value).strip()
    return value, value


def _write_env_updates(updates: dict[str, str]) -> None:
    env_path = _env_file_path()
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = set(updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue

        key, _value = line.split("=", 1)
        key = key.strip()
        if key in updates:
            new_lines.append(f"{key}={updates[key]}")
            remaining.discard(key)
        else:
            new_lines.append(line)

    if new_lines and new_lines[-1].strip():
        new_lines.append("")

    for key in sorted(remaining):
        new_lines.append(f"{key}={updates[key]}")

    env_path.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")


def _apply_runtime_setting(spec: dict, value: object, env_value: str) -> None:
    os.environ[spec["env_name"]] = env_value
    if spec["target"] == "gateway":
        settings.GATEWAY_SETTINGS[spec["setting_key"]] = value
        return
    setattr(settings, spec["setting_key"], value)


def _is_sqlite_database() -> bool:
    return settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"


def _db_type_label() -> str:
    engine = settings.DATABASES["default"]["ENGINE"]
    if "sqlite" in engine:
        return "sqlite"
    if "postgres" in engine:
        return "postgres"
    return engine.rsplit(".", 1)[-1]


def _sqlite_db_path() -> Path | None:
    if not _is_sqlite_database():
        return None
    return Path(str(settings.DATABASES["default"]["NAME"]))


def _backup_dir() -> Path:
    d = Path(settings.BASE_DIR) / "data" / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _list_backups(backup_dir: Path) -> list[dict]:
    backups = []
    for f in sorted(backup_dir.glob("*.json.gz"), reverse=True):
        backups.append({
            "filename": f.name,
            "size": f.stat().st_size,
            "created_at": f.stat().st_mtime,
            "is_legacy": False,
        })
    for f in sorted(backup_dir.glob("*.db"), reverse=True):
        backups.append({
            "filename": f.name,
            "size": f.stat().st_size,
            "created_at": f.stat().st_mtime,
            "is_legacy": True,
        })
    backups.sort(key=lambda b: b["created_at"], reverse=True)
    return backups


def _settings_context(**overrides):
    backup_dir = _backup_dir()
    db_type = _db_type_label()
    db_exists = False
    if db_type == "sqlite":
        db_path = _sqlite_db_path()
        db_exists = db_path.exists() if db_path else False
    else:
        db_exists = bool(settings.DATABASES["default"].get("NAME"))
    ctx = {
        "backups": _list_backups(backup_dir),
        "frequency": settings.GATEWAY_SETTINGS.get("backup_frequency", "weekly"),
        "db_exists": db_exists,
        "db_type": db_type,
        "runtime_sections": _build_runtime_sections(),
        "active_tab": _normalize_settings_tab(overrides.get("active_tab")),
    }
    ctx.update(overrides)
    return ctx


def _render_backup_list(request, **overrides):
    """Render only the backup-list partial for HTMX, or full page redirect."""
    ctx = _settings_context(**overrides)
    if request.htmx:
        return render(request, "gateway/settings/partials/backup_list.html", ctx)
    return redirect("gateway:backup_settings")


@login_required
def backup_settings(request):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")
    return render(
        request,
        "gateway/settings/settings.html",
        _settings_context(active_tab=_normalize_settings_tab(request.GET.get("tab"))),
    )


@login_required
@require_POST
def runtime_settings_update(request):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")

    parsed_specs: list[tuple[dict, object, str]] = []
    env_updates: dict[str, str] = {}

    try:
        for section in _RUNTIME_SETTING_SECTIONS:
            for spec in section["settings"]:
                raw_value = request.POST.get(spec["env_name"], "")
                parsed_value, env_value = _coerce_runtime_setting(spec, raw_value)
                parsed_specs.append((spec, parsed_value, env_value))
                env_updates[spec["env_name"]] = env_value
    except ValueError as exc:
        return render(
            request,
            "gateway/settings/settings.html",
            _settings_context(active_tab="runtime", runtime_error=str(exc)),
            status=400,
        )

    try:
        _write_env_updates(env_updates)
        for spec, parsed_value, env_value in parsed_specs:
            _apply_runtime_setting(spec, parsed_value, env_value)

        from gateway.api.proxy import invalidate_provider_caches
        from gateway.services.http_client import close_async_clients

        invalidate_provider_caches(None)
        async_to_sync(close_async_clients)()
    except Exception as exc:
        return render(
            request,
            "gateway/settings/settings.html",
            _settings_context(active_tab="runtime", runtime_error=__("Failed to save runtime settings: %(error)s") % {"error": exc}),
            status=500,
        )

    return render(
        request,
        "gateway/settings/settings.html",
        _settings_context(active_tab="runtime", runtime_success=__("Runtime settings saved and hot-updated.")),
    )


@login_required
@require_POST
def backup_now(request):
    backup_dir = _backup_dir()

    from django.utils import timezone
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    backup_file = backup_dir / f"backup_{timestamp}.json.gz"

    try:
        buf = io.StringIO()
        management.call_command(
            "dumpdata",
            "gateway",
            "auth",
            natural_foreign=True,
            indent=2,
            stdout=buf,
        )
        with gzip.open(str(backup_file), "wt", encoding="utf-8") as gz:
            gz.write(buf.getvalue())
    except Exception as e:
        return _render_backup_list(request, backup_error=str(e))

    return _render_backup_list(
        request,
        backup_success=__("Backup created: %(filename)s") % {"filename": backup_file.name},
    )


@login_required
def backup_download(request):
    buf = io.StringIO()
    management.call_command(
        "dumpdata",
        "gateway",
        "auth",
        natural_foreign=True,
        indent=2,
        stdout=buf,
    )
    content = buf.getvalue().encode("utf-8")

    from django.http import StreamingHttpResponse
    resp = StreamingHttpResponse(io.BytesIO(content), content_type="application/json")
    resp["Content-Disposition"] = 'attachment; filename="soloapi_backup.json"'
    resp["Content-Length"] = len(content)
    return resp


@login_required
def backup_file_download(request, filename):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename
    if file_path.exists() and ".." not in filename:
        return FileResponse(open(str(file_path), "rb"), as_attachment=True, filename=filename)
    return JsonResponse({"error": "Backup not found"}, status=404)


@login_required
@require_POST
def backup_delete(request, filename):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename
    if file_path.exists() and ".." not in filename:
        file_path.unlink()
    return _render_backup_list(request, backup_success=__("Backup deleted."))


@login_required
@require_POST
def backup_restore(request, filename):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename

    if not file_path.exists() or ".." in filename:
        return _render_backup_list(request, backup_error="Backup not found.")

    try:
        if filename.endswith(".json.gz"):
            with gzip.open(str(file_path), "rt", encoding="utf-8") as gz:
                data = gz.read()
        elif filename.endswith(".json"):
            data = file_path.read_text(encoding="utf-8")
        else:
            return _render_backup_list(request, backup_error=__("Unsupported backup format."))

        tmp = backup_dir / "_restore_tmp.json"
        tmp.write_text(data, encoding="utf-8")

        management.call_command("flush", interactive=False, verbosity=0)
        management.call_command("loaddata", str(tmp), verbosity=0)

        tmp.unlink(missing_ok=True)
    except Exception as e:
        tmp = backup_dir / "_restore_tmp.json"
        tmp.unlink(missing_ok=True)
        return _render_backup_list(request, backup_error=f"Restore failed: {e}")
        

    return _render_backup_list(
        request,
        backup_success=__("Database restored successfully. Restart recommended."),
    )


@login_required
@require_POST
def backup_upload(request):
    uploaded = request.FILES.get("database")
    if not uploaded:
        return _render_backup_list(request, backup_error=__("No file uploaded."))

    backup_dir = _backup_dir()

    from django.utils import timezone
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")

    name = uploaded.name.lower()
    if name.endswith(".gz"):
        ext = ".json.gz"
    elif name.endswith(".json"):
        ext = ".json"
    elif name.endswith(".db"):
        ext = ".db"
    else:
        ext = ".json.gz"

    dest = backup_dir / f"upload_{timestamp}{ext}"

    with open(str(dest), "wb+") as f:
        for chunk in uploaded.chunks():
            f.write(chunk)

    return _render_backup_list(
        request,
        backup_success=__("Uploaded: %(filename)s") % {"filename": dest.name},
    )
