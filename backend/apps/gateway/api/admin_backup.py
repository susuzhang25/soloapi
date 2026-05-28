import gzip
import io
import json

from django.conf import settings
from django.core import management
from django.http import FileResponse, StreamingHttpResponse
from django.utils import timezone
from ninja import Router
from ninja.errors import HttpError

from gateway.api.deps import _backup_dir, _list_backups, _require_admin
from gateway.api.schemas import BackupCreatedOut, BackupRecordOut, BackupStatusOut


router = Router(tags=["Admin"])

BACKUP_APP_LABELS = ("users", "wallet", "products", "billing", "gateway", "payment")
NULLABLE_USER_REF_MODELS = {"gateway.apikey", "gateway.requestlog"}
USER_MODEL_LABELS = {"users.user", "gateway.user"}


def _dump_project_data(stdout):
    management.call_command("dumpdata", *BACKUP_APP_LABELS, indent=2, stdout=stdout)


def _fixture_user_pks(objects: list[dict]) -> set[str]:
    return {
        str(obj.get("pk"))
        for obj in objects
        if obj.get("model") in USER_MODEL_LABELS and obj.get("pk") is not None
    }


def _existing_user_pks() -> set[str]:
    from gateway.models import User

    return {str(pk) for pk in User.objects.values_list("pk", flat=True)}


def _normalize_restore_data(data: str, valid_user_pks: set[str]) -> str:
    objects = json.loads(data)
    if not isinstance(objects, list):
        return data

    changed = False
    for obj in objects:
        if obj.get("model") not in NULLABLE_USER_REF_MODELS:
            continue
        fields = obj.get("fields")
        if not isinstance(fields, dict):
            continue
        user_id = fields.get("user")
        if user_id and str(user_id) not in valid_user_pks:
            fields["user"] = None
            changed = True

    if not changed:
        return data
    return json.dumps(objects, ensure_ascii=False, indent=2)


def _fixture_table_names(objects: list[dict]) -> list[str]:
    from django.apps import apps

    table_names = []
    seen = set()
    for obj in objects:
        model_label = obj.get("model")
        if not isinstance(model_label, str) or "." not in model_label:
            continue
        app_label, model_name = model_label.split(".", 1)
        try:
            model = apps.get_model(app_label, model_name)
        except LookupError:
            continue
        table_name = model._meta.db_table
        if table_name not in seen:
            seen.add(table_name)
            table_names.append(table_name)
    return table_names


def _flush_fixture_tables(objects: list[dict]) -> None:
    from django.core.management.color import no_style
    from django.db import connection

    table_names = _fixture_table_names(objects)
    if not table_names:
        return

    sql_list = connection.ops.sql_flush(no_style(), table_names, reset_sequences=True, allow_cascade=True)
    with connection.cursor() as cursor:
        for sql in sql_list:
            cursor.execute(sql)


@router.get("/admin/backup/status", response=BackupStatusOut)
@_require_admin
def backup_status(request):
    backups = _list_backups()
    frequency = settings.GATEWAY_SETTINGS.get("backup_frequency", "weekly")
    return {
        "running": False,
        "frequency": frequency,
        "last_backup_at": backups[0]["created_at"] if backups else None,
        "next_backup_at": None,
    }


@router.post("/admin/backup/now", response=BackupCreatedOut)
@_require_admin
def backup_now(request):
    backup_dir = _backup_dir()
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    backup_file = backup_dir / f"backup_{timestamp}.json.gz"

    buf = io.StringIO()
    _dump_project_data(buf)
    with gzip.open(str(backup_file), "wt", encoding="utf-8") as gz:
        gz.write(buf.getvalue())

    return {
        "filename": backup_file.name,
        "size_bytes": backup_file.stat().st_size,
        "created_at": int(backup_file.stat().st_mtime),
        "reason": "手动备份",
    }


@router.put("/admin/backup/frequency")
@_require_admin
def set_backup_frequency(request, frequency: str):
    if frequency not in ("daily", "weekly", "monthly"):
        raise HttpError(400, "无效的备份频率")
    settings.GATEWAY_SETTINGS["backup_frequency"] = frequency
    return {"frequency": frequency}


@router.get("/admin/backup/list", response=list[BackupRecordOut])
@_require_admin
def list_backups(request):
    return _list_backups()


@router.post("/admin/backup/upload")
@_require_admin
def upload_backup(request, filename: str = "upload"):
    body = request.body
    if not body:
        raise HttpError(400, "未上传文件")

    backup_dir = _backup_dir()
    ts = timezone.now().strftime("%Y%m%d_%H%M%S")

    name = filename.lower()
    if name.endswith(".gz"):
        ext = ".json.gz"
    elif name.endswith(".json"):
        ext = ".json"
    elif name.endswith(".db"):
        ext = ".db"
    else:
        ext = ".json.gz"

    dest = backup_dir / f"upload_{ts}{ext}"
    dest.write_bytes(body)

    return {
        "filename": dest.name,
        "size_bytes": dest.stat().st_size,
        "created_at": int(dest.stat().st_mtime),
        "reason": "上传",
    }


@router.delete("/admin/backup/{filename}")
@_require_admin
def delete_backup(request, filename: str):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename
    if file_path.exists() and ".." not in filename:
        file_path.unlink()
    return {"detail": "已删除"}


@router.post("/admin/backup/{filename}/restore")
@_require_admin
def restore_backup(request, filename: str):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename

    if not file_path.exists() or ".." in filename:
        raise HttpError(404, "备份不存在")

    # Create safety backup first
    safety = None
    try:
        ts = timezone.now().strftime("%Y%m%d_%H%M%S")
        safety_file = backup_dir / f"pre_restore_{ts}.json.gz"
        buf = io.StringIO()
        _dump_project_data(buf)
        with gzip.open(str(safety_file), "wt", encoding="utf-8") as gz:
            gz.write(buf.getvalue())
        safety = {
            "filename": safety_file.name,
            "size_bytes": safety_file.stat().st_size,
            "created_at": int(safety_file.stat().st_mtime),
            "reason": "还原前安全备份",
        }
    except Exception:
        pass

    try:
        if filename.endswith(".json.gz"):
            with gzip.open(str(file_path), "rt", encoding="utf-8") as gz:
                data = gz.read()
        elif filename.endswith(".json"):
            data = file_path.read_text(encoding="utf-8")
        else:
            raise HttpError(400, "不支持该备份格式")

        objects = json.loads(data)
        fixture_user_pks = _fixture_user_pks(objects) if isinstance(objects, list) else set()
        includes_users = bool(fixture_user_pks)
        valid_user_pks = fixture_user_pks if includes_users else _existing_user_pks()
        data = _normalize_restore_data(data, valid_user_pks)

        tmp = backup_dir / "_restore_tmp.json"
        tmp.write_text(data, encoding="utf-8")
        if includes_users:
            management.call_command("flush", interactive=False, verbosity=0)
            management.call_command("migrate", "--run-syncdb", verbosity=0)
        elif isinstance(objects, list):
            _flush_fixture_tables(objects)
        management.call_command("loaddata", str(tmp), verbosity=0)
        tmp.unlink(missing_ok=True)
    except Exception as e:
        tmp = backup_dir / "_restore_tmp.json"
        tmp.unlink(missing_ok=True)
        raise HttpError(500, f"还原失败: {e}")

    return {
        "filename": filename,
        "restored_at": int(timezone.now().timestamp()),
        "safety_backup": safety,
    }


@router.get("/admin/backup/database/download")
@_require_admin
def download_database(request):
    buf = io.StringIO()
    _dump_project_data(buf)
    content = buf.getvalue().encode("utf-8")

    resp = StreamingHttpResponse(io.BytesIO(content), content_type="application/json")
    resp["Content-Disposition"] = 'attachment; filename="soloapi_backup.json"'
    resp["Content-Length"] = len(content)
    return resp


@router.get("/admin/backup/{filename}/download")
@_require_admin
def download_backup(request, filename: str):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename
    if file_path.exists() and ".." not in filename:
        return FileResponse(open(str(file_path), "rb"), as_attachment=True, filename=filename)
    raise HttpError(404, "备份不存在")
