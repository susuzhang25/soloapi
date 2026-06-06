import gzip
import io
import json

from django.core import management
from django.http import FileResponse, StreamingHttpResponse
from django.utils import timezone
from gateway.api.deps import _require_admin
from gateway.api.schemas import (
    BackupCreatedOut,
    BackupPlanIn,
    BackupPlanOut,
    BackupR2SettingsIn,
    BackupR2SettingsOut,
    BackupR2TestOut,
    BackupRecordOut,
    BackupStatusOut,
    BackupTargetSettingsIn,
    BackupTargetSettingsOut,
)
from gateway.models import BackupFileRecord, BackupPlan, GatewaySettings
from gateway.services.backup import (
    backup_dir,
    backup_file_record_to_dict,
    backup_plan_to_dict,
    backup_r2_settings_to_dict,
    backup_target_settings_to_dict,
    create_backup,
    create_backup_plan,
    delete_backup_record_file,
    dump_project_data,
    execute_backup_plan,
    list_backup_plan_records,
    list_backup_plans,
    next_backup_at,
    test_backup_plan,
    test_r2_settings,
    test_server_backup_settings,
    update_backup_plan,
    update_backup_target_settings,
    update_r2_settings,
)
from gateway.services.backup import (
    list_backups as list_local_backups,
)
from ninja import Router
from ninja.errors import HttpError

router = Router(tags=["Admin"])

NULLABLE_USER_REF_MODELS = {"gateway.apikey", "gateway.requestlog"}
USER_MODEL_LABELS = {"users.user", "gateway.user"}


def _dump_project_data(stdout):
    dump_project_data(stdout)


def _fixture_user_pks(objects: list[dict]) -> set[str]:
    return {
        str(obj.get("pk")) for obj in objects if obj.get("model") in USER_MODEL_LABELS and obj.get("pk") is not None
    }


def _existing_user_pks() -> set[str]:
    from apps.users.models import User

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

    changed = _ensure_fixture_workspaces(objects) or changed
    if not changed:
        return data
    return json.dumps(objects, ensure_ascii=False, indent=2)


def _ensure_fixture_workspaces(objects: list[dict]) -> bool:
    existing_workspace_pks = {
        str(obj.get("pk"))
        for obj in objects
        if obj.get("model") == "workspaces.workspace" and obj.get("pk") is not None
    }
    referenced_workspace_pks: dict[str, str] = {}

    from django.apps import apps
    from django.db import models

    workspace_model = apps.get_model("workspaces", "Workspace")
    for obj in objects:
        model_label = obj.get("model")
        fields = obj.get("fields")
        if not isinstance(model_label, str) or "." not in model_label or not isinstance(fields, dict):
            continue
        app_label, model_name = model_label.split(".", 1)
        try:
            model = apps.get_model(app_label, model_name)
        except LookupError:
            continue
        for field in model._meta.fields:
            if not isinstance(field, models.ForeignKey) or field.remote_field.model is not workspace_model:
                continue
            workspace_pk = fields.get(field.name)
            if not workspace_pk:
                continue
            workspace_pk = str(workspace_pk)
            if workspace_pk in existing_workspace_pks:
                continue
            workspace_type = "official" if model_label == "products.productdefinition" and fields.get("is_official") else "personal"
            if referenced_workspace_pks.get(workspace_pk) != "official":
                referenced_workspace_pks[workspace_pk] = workspace_type

    missing_workspace_pks = [pk for pk in referenced_workspace_pks if pk not in existing_workspace_pks]
    if not missing_workspace_pks:
        return False

    now = timezone.now().isoformat()
    workspace_objects = []
    for workspace_pk in missing_workspace_pks:
        short_pk = workspace_pk.replace("-", "")[:12]
        workspace_objects.append(
            {
                "model": "workspaces.workspace",
                "pk": workspace_pk,
                "fields": {
                    "name": f"Restored Workspace {short_pk}",
                    "slug": f"restored-{short_pk}",
                    "type": referenced_workspace_pks[workspace_pk],
                    "owner_account": None,
                    "status": "active",
                    "settings": {"restored_placeholder": True},
                    "created_at": now,
                    "updated_at": now,
                },
            }
        )
    objects[:0] = workspace_objects
    return True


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
    backups = list_local_backups()
    gateway_settings = GatewaySettings.load()
    return {
        "running": gateway_settings.backup_auto_enabled,
        "auto_enabled": gateway_settings.backup_auto_enabled,
        "frequency": gateway_settings.backup_frequency,
        "last_backup_at": backups[0]["created_at"] if backups else None,
        "next_backup_at": next_backup_at(gateway_settings),
        "r2": backup_r2_settings_to_dict(gateway_settings),
        "target": backup_target_settings_to_dict(gateway_settings),
    }


@router.post("/admin/backup/now", response=BackupCreatedOut)
@_require_admin
def backup_now(request):
    return create_backup(reason="手动备份")


@router.put("/admin/backup/frequency")
@_require_admin
def set_backup_frequency(request, frequency: str):
    if frequency not in ("daily", "weekly", "monthly"):
        raise HttpError(400, "无效的备份频率")
    gateway_settings = GatewaySettings.load()
    gateway_settings.backup_frequency = frequency
    gateway_settings.save(update_fields=["backup_frequency", "updated_at"])
    return {"frequency": frequency}


@router.put("/admin/backup/r2", response=BackupR2SettingsOut)
@_require_admin
def set_backup_r2_settings(request, payload: BackupR2SettingsIn):
    gateway_settings = update_r2_settings(payload.dict(exclude_unset=True))
    return backup_r2_settings_to_dict(gateway_settings)


@router.put("/admin/backup/target", response=BackupTargetSettingsOut)
@_require_admin
def set_backup_target_settings(request, payload: BackupTargetSettingsIn):
    try:
        gateway_settings = update_backup_target_settings(payload.dict(exclude_unset=True))
    except ValueError as exc:
        raise HttpError(400, str(exc))
    return backup_target_settings_to_dict(gateway_settings)


@router.get("/admin/backup/plans", response=list[BackupPlanOut])
@_require_admin
def get_backup_plans(request):
    return list_backup_plans()


@router.post("/admin/backup/plans", response=BackupPlanOut)
@_require_admin
def post_backup_plan(request, payload: BackupPlanIn):
    try:
        plan = create_backup_plan(payload.dict(exclude_unset=True))
    except ValueError as exc:
        raise HttpError(400, str(exc))
    return backup_plan_to_dict(plan)


@router.put("/admin/backup/plans/{plan_id}", response=BackupPlanOut)
@_require_admin
def put_backup_plan(request, plan_id: str, payload: BackupPlanIn):
    plan = BackupPlan.objects.filter(id=plan_id).first()
    if not plan:
        raise HttpError(404, "Backup plan not found")
    try:
        plan = update_backup_plan(plan, payload.dict(exclude_unset=True))
    except ValueError as exc:
        raise HttpError(400, str(exc))
    return backup_plan_to_dict(plan)


@router.delete("/admin/backup/plans/{plan_id}")
@_require_admin
def delete_backup_plan(request, plan_id: str):
    BackupPlan.objects.filter(id=plan_id).delete()
    return {"detail": "Backup plan deleted"}


@router.post("/admin/backup/plans/{plan_id}/run", response=BackupCreatedOut)
@_require_admin
def run_backup_plan_now(request, plan_id: str):
    plan = BackupPlan.objects.filter(id=plan_id).first()
    if not plan:
        raise HttpError(404, "Backup plan not found")
    return execute_backup_plan(plan, reason="manual plan backup")


@router.get("/admin/backup/plans/{plan_id}/records", response=list[BackupRecordOut])
@_require_admin
def get_backup_plan_records(request, plan_id: str):
    plan = BackupPlan.objects.filter(id=plan_id).first()
    if not plan:
        raise HttpError(404, "Backup plan not found")
    return list_backup_plan_records(plan)


@router.post("/admin/backup/plans/{plan_id}/test", response=BackupR2TestOut)
@_require_admin
def test_backup_plan_target(request, plan_id: str):
    plan = BackupPlan.objects.filter(id=plan_id).first()
    if not plan:
        raise HttpError(404, "Backup plan not found")
    try:
        result = test_backup_plan(plan)
        plan.last_error = ""
        plan.save(update_fields=["last_error", "updated_at"])
        return result
    except Exception as exc:
        plan.last_error = str(exc)[:4000]
        plan.save(update_fields=["last_error", "updated_at"])
        raise HttpError(400, f"Backup plan test failed: {exc}")


@router.post("/admin/backup/r2/test", response=BackupR2TestOut)
@_require_admin
def test_backup_r2(request):
    try:
        return test_r2_settings()
    except Exception as exc:
        gateway_settings = GatewaySettings.load()
        gateway_settings.backup_r2_last_error = str(exc)[:2000]
        gateway_settings.save(update_fields=["backup_r2_last_error", "updated_at"])
        raise HttpError(400, f"Cloudflare R2 测试失败: {exc}")


@router.post("/admin/backup/server/test", response=BackupR2TestOut)
@_require_admin
def test_backup_server(request):
    try:
        return test_server_backup_settings()
    except Exception as exc:
        gateway_settings = GatewaySettings.load()
        gateway_settings.backup_server_last_error = str(exc)[:2000]
        gateway_settings.save(update_fields=["backup_server_last_error", "updated_at"])
        raise HttpError(400, f"Server backup test failed: {exc}")


@router.get("/admin/backup/list", response=list[BackupRecordOut])
@_require_admin
def list_backups(request):
    records = [backup_file_record_to_dict(record) for record in BackupFileRecord.objects.select_related("plan").all()]
    recorded_filenames = {record["filename"] for record in records}
    for backup in list_local_backups():
        if backup["filename"] in recorded_filenames:
            continue
        records.append(
            {
                "id": None,
                "plan_id": "",
                "filename": backup["filename"],
                "size_bytes": backup["size_bytes"],
                "created_at": backup["created_at"],
                "reason": "",
                "target": "local",
                "remote_uploaded": False,
                "remote_key": "",
                "remote_error": "",
            }
        )
    return sorted(records, key=lambda item: item.get("created_at") or 0, reverse=True)


@router.post("/admin/backup/upload")
@_require_admin
def upload_backup(request, filename: str = "upload"):
    body = request.body
    if not body:
        raise HttpError(400, "未上传文件")

    backup_dir_path = backup_dir()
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

    dest = backup_dir_path / f"upload_{ts}{ext}"
    dest.write_bytes(body)
    record = BackupFileRecord.objects.create(
        plan=None,
        filename=dest.name,
        size_bytes=dest.stat().st_size,
        reason="upload",
        target="local",
        remote_uploaded=False,
        remote_key="",
        remote_error="",
    )

    return {
        "id": str(record.id),
        "filename": dest.name,
        "size_bytes": dest.stat().st_size,
        "created_at": int(dest.stat().st_mtime),
        "reason": "上传",
    }


@router.delete("/admin/backup/{filename}")
@_require_admin
def delete_backup(request, filename: str):
    backup_file = backup_dir() / filename
    if backup_file.exists() and ".." not in filename:
        backup_file.unlink()
    return {"detail": "已删除"}


@router.delete("/admin/backup/records/{record_id}")
@_require_admin
def delete_backup_record(request, record_id: str):
    record = BackupFileRecord.objects.filter(id=record_id).first()
    if not record:
        raise HttpError(404, "Backup record not found")
    try:
        delete_backup_record_file(record)
    except Exception as exc:
        raise HttpError(400, f"Backup record cleanup failed: {exc}")
    record.delete()
    return {"detail": "Backup record deleted"}


@router.post("/admin/backup/{filename}/restore")
@_require_admin
def restore_backup(request, filename: str):
    backup_dir_path = backup_dir()
    file_path = backup_dir_path / filename

    if not file_path.exists() or ".." in filename:
        raise HttpError(404, "备份不存在")

    safety = None
    try:
        ts = timezone.now().strftime("%Y%m%d_%H%M%S")
        safety_file = backup_dir_path / f"pre_restore_{ts}.json.gz"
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

    tmp = backup_dir_path / "_restore_tmp.json"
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
        objects = json.loads(data)

        tmp.write_text(data, encoding="utf-8")
        if includes_users:
            management.call_command("flush", interactive=False, verbosity=0)
            management.call_command("migrate", "--run-syncdb", verbosity=0)
        elif isinstance(objects, list):
            _flush_fixture_tables(objects)
        management.call_command("loaddata", str(tmp), verbosity=0)
        tmp.unlink(missing_ok=True)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise HttpError(500, f"还原失败: {exc}")

    return {
        "filename": filename,
        "restored_at": int(timezone.now().timestamp()),
        "safety_backup": safety,
    }


@router.post("/admin/backup/records/{record_id}/restore")
@_require_admin
def restore_backup_record(request, record_id: str):
    record = BackupFileRecord.objects.filter(id=record_id).first()
    if not record:
        raise HttpError(404, "Backup record not found")
    return restore_backup(request, record.filename)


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


@router.get("/admin/backup/records/{record_id}/download")
@_require_admin
def download_backup_record(request, record_id: str):
    record = BackupFileRecord.objects.filter(id=record_id).first()
    if not record:
        raise HttpError(404, "Backup record not found")
    return download_backup(request, record.filename)


@router.get("/admin/backup/{filename}/download")
@_require_admin
def download_backup(request, filename: str):
    file_path = backup_dir() / filename
    if file_path.exists() and ".." not in filename:
        return FileResponse(open(str(file_path), "rb"), as_attachment=True, filename=filename)
    raise HttpError(404, "备份不存在")
