"""Database backup service."""
from __future__ import annotations

import asyncio
import shutil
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
        settings = get_settings()
        db_path = settings.db_abs_path
        backup_dir = db_path.parent / "backup"
        target = backup_dir / filename
        if not target.exists() or not target.is_file():
            return False
        if backup_dir not in target.resolve().parents and target.resolve().parent != backup_dir.resolve():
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
