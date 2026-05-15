"""Database backup service."""
from __future__ import annotations

import asyncio
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Optional

from app.core.config import get_settings
from app.core.logger import get_logger

logger = get_logger(__name__)

INTERVAL_SECONDS = {"daily": 86400, "weekly": 604800, "monthly": 2592000}


class BackupService:
    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._frequency: str = "weekly"
        self._last_backup_at: float = 0
        self._running = False
        self._lock = asyncio.Lock()

    @property
    def frequency(self) -> str:
        return self._frequency

    @property
    def last_backup_at(self) -> float:
        return self._last_backup_at

    def next_backup_at(self) -> Optional[float]:
        if not self._running:
            return None
        interval = INTERVAL_SECONDS.get(self._frequency, 604800)
        return self._last_backup_at + interval

    def start(self, frequency: str = "weekly") -> None:
        self._frequency = frequency
        self._running = True
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="backup_scheduler")
        logger.info("backup_service_started", frequency=frequency)

    def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
        logger.info("backup_service_stopped")

    async def _loop(self) -> None:
        while self._running:
            try:
                interval = INTERVAL_SECONDS.get(self._frequency, 604800)
                await asyncio.sleep(interval)
                if self._running:
                    await self.backup_now("scheduled")
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.error("backup_loop_error", error=str(e))
                await asyncio.sleep(60)

    async def backup_now(self, reason: str = "manual") -> dict:
        async with self._lock:
            return await self._backup_now_unlocked(reason)

    async def _backup_now_unlocked(self, reason: str = "manual") -> dict:
        settings = get_settings()
        db_path = settings.db_abs_path
        if not db_path.exists():
            raise FileNotFoundError(f"Database not found: {db_path}")

        backup_dir = db_path.parent / "backup"
        backup_dir.mkdir(parents=True, exist_ok=True)

        ts = int(time.time())
        stem = db_path.stem
        suffix = db_path.suffix
        filename = f"{stem}_{ts}_{reason}{suffix}"
        dest = backup_dir / filename

        shutil.copy2(str(db_path), str(dest))

        self._last_backup_at = time.time()
        file_size = dest.stat().st_size

        logger.info("backup_created", file=str(dest), size=file_size, reason=reason)

        return {
            "filename": filename,
            "size_bytes": file_size,
            "created_at": ts,
            "reason": reason,
        }

    def _resolve_backup_file(self, filename: str) -> Path:
        settings = get_settings()
        db_path = settings.db_abs_path
        backup_dir = (db_path.parent / "backup").resolve()
        target = (backup_dir / filename).resolve()
        if target.parent != backup_dir:
            raise ValueError("Invalid backup filename")
        if not target.exists() or not target.is_file() or target.suffix != ".db":
            raise FileNotFoundError(f"Backup not found: {filename}")
        return target

    def current_database_path(self) -> Path:
        db_path = get_settings().db_abs_path
        if not db_path.exists() or not db_path.is_file():
            raise FileNotFoundError(f"Database not found: {db_path}")
        return db_path

    def backup_file_path(self, filename: str) -> Path:
        return self._resolve_backup_file(filename)

    @staticmethod
    def _validate_sqlite_database(path: Path) -> None:
        uri = f"file:{path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise ValueError(f"Backup integrity check failed: {result[0] if result else 'unknown'}")
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='providers'"
            ).fetchone()
            if not tables:
                raise ValueError("Backup is not a SoloAPI database")
        finally:
            conn.close()

    async def save_uploaded_database(self, filename: str, content: bytes) -> dict:
        if not content:
            raise ValueError("Uploaded database is empty")

        async with self._lock:
            settings = get_settings()
            db_path = settings.db_abs_path
            backup_dir = db_path.parent / "backup"
            backup_dir.mkdir(parents=True, exist_ok=True)

            original_name = Path(filename or "uploaded.db").name
            original_stem = Path(original_name).stem or "uploaded"
            safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in original_stem)
            ts = int(time.time())
            dest = backup_dir / f"{safe_stem}_{ts}_uploaded.db"

            await asyncio.to_thread(dest.write_bytes, content)
            try:
                await asyncio.to_thread(self._validate_sqlite_database, dest)
            except Exception:
                try:
                    dest.unlink()
                except FileNotFoundError:
                    pass
                raise

            stat = dest.stat()
            logger.info("backup_uploaded", filename=dest.name, size=stat.st_size)
            return {
                "filename": dest.name,
                "size_bytes": stat.st_size,
                "created_at": int(stat.st_mtime),
                "reason": "uploaded",
            }

    async def restore_backup(self, filename: str) -> dict:
        async with self._lock:
            target = self._resolve_backup_file(filename)
            await asyncio.to_thread(self._validate_sqlite_database, target)

            from app.db.engine import create_all_tables, dispose_engine, init_engine
            from app.services.key_pool_service import get_key_pool_service
            from app.services.model_mapping_service import get_model_mapping_service
            from app.services.model_pool import init_model_pool
            from app.services.provider_pool import init_pool

            settings = get_settings()
            db_path = settings.db_abs_path
            await dispose_engine()

            safety_backup: Optional[dict] = None
            try:
                if db_path.exists():
                    safety_backup = await self._backup_now_unlocked("before_restore")

                await asyncio.to_thread(shutil.copy2, str(target), str(db_path))

                db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
                init_engine(db_url)
                await create_all_tables()

                await init_pool()
                await get_key_pool_service().reload()
                await get_model_mapping_service().reload()
                await init_model_pool()
            except Exception:
                db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
                init_engine(db_url)
                raise

            logger.info(
                "backup_restored",
                filename=filename,
                safety_backup=safety_backup["filename"] if safety_backup else None,
            )
            return {
                "filename": filename,
                "restored_at": int(time.time()),
                "safety_backup": safety_backup,
            }

    async def set_frequency(self, frequency: str) -> None:
        if frequency not in INTERVAL_SECONDS:
            raise ValueError(f"Invalid frequency: {frequency}")
        self._frequency = frequency
        self.stop()
        self.start(frequency)
        logger.info("backup_frequency_changed", frequency=frequency)

    async def list_backups(self) -> list[dict]:
        settings = get_settings()
        db_path = settings.db_abs_path
        backup_dir = db_path.parent / "backup"
        if not backup_dir.exists():
            return []

        result = []
        for f in sorted(backup_dir.iterdir(), reverse=True):
            if f.is_file() and f.suffix == ".db":
                stat = f.stat()
                result.append({
                    "filename": f.name,
                    "size_bytes": stat.st_size,
                    "created_at": int(stat.st_mtime),
                })
        return result

    async def delete_backup(self, filename: str) -> bool:
        try:
            target = self._resolve_backup_file(filename)
        except (FileNotFoundError, ValueError):
            return False
        target.unlink()
        logger.info("backup_deleted", filename=filename)
        return True

    def get_status(self) -> dict:
        return {
            "running": self._running,
            "frequency": self._frequency,
            "last_backup_at": self._last_backup_at,
            "next_backup_at": self.next_backup_at(),
        }


_service: Optional[BackupService] = None


def init_backup_service() -> BackupService:
    global _service
    _service = BackupService()
    return _service


def get_backup_service() -> BackupService:
    if _service is None:
        raise RuntimeError("BackupService not initialized")
    return _service
