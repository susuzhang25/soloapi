import os
import shutil
from pathlib import Path
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.http import HttpResponse, FileResponse, JsonResponse
from django.views.decorators.http import require_POST
from django.conf import settings

from gateway.models import User


def _is_sqlite_database() -> bool:
    return settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"


def _sqlite_db_path() -> Path | None:
    if not _is_sqlite_database():
        return None
    return Path(str(settings.DATABASES["default"]["NAME"]))


@login_required
def backup_settings(request):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")

    backup_dir = Path(settings.BASE_DIR) / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    db_path = _sqlite_db_path()

    backups = []
    if backup_dir.exists():
        for f in sorted(backup_dir.glob("*.db"), reverse=True):
            backups.append({
                "filename": f.name,
                "size": f.stat().st_size,
                "created_at": f.stat().st_mtime,
            })

    frequency = settings.GATEWAY_SETTINGS.get("backup_frequency", "weekly")

    return render(request, "gateway/settings/settings.html", {
        "backups": backups,
        "frequency": frequency,
        "db_exists": db_path.exists() if db_path else False,
        "backup_disabled_reason": None if db_path else "Backups are only available for SQLite deployments.",
    })


@login_required
@require_POST
def backup_now(request):
    db_path = _sqlite_db_path()
    if db_path is None:
        return JsonResponse({"error": "Backup is only supported for SQLite"}, status=400)
    if not db_path.exists():
        return JsonResponse({"error": "Database not found"}, status=404)

    backup_dir = Path(settings.BASE_DIR) / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    from django.utils import timezone
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    backup_file = backup_dir / f"backup_{timestamp}.db"
    shutil.copy2(str(db_path), str(backup_file))

    if request.htmx:
        return HttpResponse("Backup created")
    return JsonResponse({"status": "ok", "filename": backup_file.name})


@login_required
def backup_download(request):
    db_path = _sqlite_db_path()
    if db_path is None:
        return JsonResponse({"error": "Download is only supported for SQLite"}, status=400)
    if db_path.exists():
        return FileResponse(open(str(db_path), "rb"), as_attachment=True, filename="api_gateway.db")
    return JsonResponse({"error": "Database not found"}, status=404)


@login_required
def backup_file_download(request, filename):
    backup_dir = Path(settings.BASE_DIR) / "data" / "backups"
    file_path = backup_dir / filename
    if file_path.exists() and ".." not in filename:
        return FileResponse(open(str(file_path), "rb"), as_attachment=True, filename=filename)
    return JsonResponse({"error": "Backup not found"}, status=404)


@login_required
@require_POST
def backup_delete(request, filename):
    backup_dir = Path(settings.BASE_DIR) / "data" / "backups"
    file_path = backup_dir / filename
    if file_path.exists() and ".." not in filename:
        file_path.unlink()
    if request.htmx:
        return HttpResponse("")
    return JsonResponse({"status": "ok"})


@login_required
@require_POST
def backup_restore(request, filename):
    backup_dir = Path(settings.BASE_DIR) / "data" / "backups"
    file_path = backup_dir / filename
    db_path = _sqlite_db_path()
    if db_path is None:
        return JsonResponse({"error": "Restore is only supported for SQLite"}, status=400)
    if file_path.exists() and ".." not in filename:
        shutil.copy2(str(file_path), str(db_path))
        if request.htmx:
            return HttpResponse("Database restored. Restart required.")
        return JsonResponse({"status": "ok", "message": "Restart required"})
    return JsonResponse({"error": "Backup not found"}, status=404)


@login_required
@require_POST
def backup_upload(request):
    uploaded = request.FILES.get("database")
    if not uploaded:
        return JsonResponse({"error": "No file uploaded"}, status=400)

    backup_dir = Path(settings.BASE_DIR) / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    from django.utils import timezone
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"upload_{timestamp}.db"

    with open(str(dest), "wb+") as f:
        for chunk in uploaded.chunks():
            f.write(chunk)

    if request.htmx:
        return HttpResponse("File uploaded")
    return JsonResponse({"status": "ok", "filename": dest.name})
