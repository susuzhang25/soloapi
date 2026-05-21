"""Management command: import data from FastAPI SQLite database into Django.

Usage:
    python manage.py import_fastapi_db --source path/to/api_gateway.db [--dry-run]

Tables migrated (in dependency order):
    users → gateway.User
    providers → gateway.Provider
    api_keys → gateway.ApiKey
    transactions → gateway.Transaction
    provider_keys → gateway.ProviderKey

Rows that already exist (matched by primary key or unique constraint) are
skipped, so the command is safe to re-run.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction as db_transaction
from django.utils import timezone as tz

from gateway.models import ApiKey, Provider, ProviderKey, Transaction, User


def _epoch_to_dt(ts: int | None) -> datetime | None:
    if ts is None:
        return None
    # Auto-detect millisecond vs second timestamps.
    # Timestamps > 10_000_000_000 (> year 2286 in seconds) are treated as ms.
    if ts > 10_000_000_000:
        ts = ts // 1000
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        return None


def _to_decimal(value, default=Decimal("0")) -> Decimal:
    if value is None:
        return default
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return default


def _to_uuid(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


class Command(BaseCommand):
    help = "Import providers, users, api_keys, transactions and provider_keys from a FastAPI SQLite database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--source",
            required=True,
            help="Path to the FastAPI SQLite database file (api_gateway.db).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Parse and report what would be imported without writing to the database.",
        )

    def handle(self, *args, **options):
        source = Path(options["source"])
        if not source.exists():
            raise CommandError(f"Source database not found: {source}")

        dry_run: bool = options["dry_run"]
        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN – no data will be written."))

        conn = sqlite3.connect(str(source))
        conn.row_factory = sqlite3.Row

        stats = {k: {"created": 0, "skipped": 0} for k in ("users", "providers", "api_keys", "transactions", "provider_keys")}

        try:
            with db_transaction.atomic():
                self._import_users(conn, stats, dry_run)
                self._import_providers(conn, stats, dry_run)
                self._import_api_keys(conn, stats, dry_run)
                self._import_transactions(conn, stats, dry_run)
                self._import_provider_keys(conn, stats, dry_run)

                if dry_run:
                    # Roll back everything — writes were only needed to satisfy FK checks.
                    db_transaction.set_rollback(True)
        finally:
            conn.close()

        self.stdout.write(self.style.SUCCESS("\nImport summary:"))
        for table, counts in stats.items():
            self.stdout.write(
                f"  {table}: {counts['created']} created, {counts['skipped']} skipped"
            )

    # ── Per-table importers ───────────────────────────────────────────────────

    def _import_users(self, conn: sqlite3.Connection, stats: dict, dry_run: bool) -> None:
        rows = conn.execute("SELECT * FROM users").fetchall()
        self.stdout.write(f"Importing {len(rows)} users…")

        for row in rows:
            uid = _to_uuid(row["id"])
            if uid is None:
                self.stdout.write(self.style.WARNING(f"  Skipping user with invalid id: {row['id']}"))
                stats["users"]["skipped"] += 1
                continue

            if User.objects.filter(pk=uid).exists():
                stats["users"]["skipped"] += 1
                continue
            if User.objects.filter(username=row["username"]).exists():
                stats["users"]["skipped"] += 1
                continue

            user = User(
                id=uid,
                username=row["username"],
                email=row["email"] or "",
                display_name=row["display_name"] or row["username"],
                # FastAPI stores raw password hashes — mark as unusable so Django
                # auth never accidentally accepts them; admins can reset passwords.
                password="!imported_from_fastapi",
                role=row["role"] or "user",
                status=row["status"] or "active",
                balance=_to_decimal(row["balance"]),
                notes=row["notes"] or "",
            )
            user.save()
            # Override auto_now_add timestamps via queryset update.
            ts_fields: dict = {}
            if row["created_at"]:
                ts_fields["created_at"] = _epoch_to_dt(row["created_at"])
            if row["last_login_at"]:
                ts_fields["last_login_at"] = _epoch_to_dt(row["last_login_at"])
            if ts_fields:
                User.objects.filter(pk=uid).update(**ts_fields)

            stats["users"]["created"] += 1

    def _import_providers(self, conn: sqlite3.Connection, stats: dict, dry_run: bool) -> None:
        rows = conn.execute("SELECT * FROM providers").fetchall()
        self.stdout.write(f"Importing {len(rows)} providers…")

        for row in rows:
            pid = _to_uuid(row["id"])
            if pid is None:
                stats["providers"]["skipped"] += 1
                continue

            if Provider.objects.filter(pk=pid).exists():
                stats["providers"]["skipped"] += 1
                continue

            supported_models = row["supported_models"]
            if isinstance(supported_models, str):
                try:
                    supported_models = json.loads(supported_models)
                except (json.JSONDecodeError, TypeError):
                    supported_models = []

            def _json_field(val):
                if val is None:
                    return None
                if isinstance(val, str):
                    try:
                        return json.loads(val)
                    except (json.JSONDecodeError, TypeError):
                        return None
                return val

            provider = Provider(
                id=pid,
                name=row["name"],
                provider_type=row["provider_type"] or "",
                app_type=row["app_type"] or "generic",
                api_key=row["api_key"] or "",
                api_key_header=row["api_key_header"] or "Authorization",
                base_url=row["base_url"] or "",
                default_model=row["default_model"] or "",
                supported_models=supported_models or [],
                category=row["category"] or "",
                website_url=row["website_url"] or "",
                icon=row["icon"] or "",
                icon_color=row["icon_color"] or "",
                cost_multiplier=_to_decimal(row["cost_multiplier"], Decimal("1.0")),
                limit_daily_usd=_to_decimal(row["limit_daily_usd"]) if row["limit_daily_usd"] else None,
                limit_monthly_usd=_to_decimal(row["limit_monthly_usd"]) if row["limit_monthly_usd"] else None,
                limit_requests_per_minute=row["limit_requests_per_minute"],
                limit_tokens_per_minute=row["limit_tokens_per_minute"],
                is_enabled=bool(row["is_enabled"]),
                is_current=bool(row["is_current"]),
                in_failover_queue=bool(row["in_failover_queue"]),
                weight=row["weight"] if row["weight"] is not None else 100,
                sort_index=row["sort_index"],
                config=_json_field(row["config"]),
                headers=_json_field(row["headers"]),
                params=_json_field(row["params"]),
                notes=row["notes"] or "",
            )
            provider.save()
            ts_fields: dict = {}
            if row["created_at"]:
                ts_fields["created_at"] = _epoch_to_dt(row["created_at"])
            if row["updated_at"]:
                ts_fields["updated_at"] = _epoch_to_dt(row["updated_at"])
            if ts_fields:
                Provider.objects.filter(pk=pid).update(**ts_fields)

            stats["providers"]["created"] += 1

    def _import_api_keys(self, conn: sqlite3.Connection, stats: dict, dry_run: bool) -> None:
        rows = conn.execute("SELECT * FROM api_keys").fetchall()
        self.stdout.write(f"Importing {len(rows)} api_keys…")

        for row in rows:
            kid = _to_uuid(row["id"])
            if kid is None:
                stats["api_keys"]["skipped"] += 1
                continue

            if ApiKey.objects.filter(pk=kid).exists():
                stats["api_keys"]["skipped"] += 1
                continue
            if ApiKey.objects.filter(key_hash=row["key_hash"]).exists():
                stats["api_keys"]["skipped"] += 1
                continue

            provider = None
            if row["provider_id"]:
                pid = _to_uuid(row["provider_id"])
                if pid:
                    provider = Provider.objects.filter(pk=pid).first()

            user = None
            if row["user_id"]:
                uid = _to_uuid(row["user_id"])
                if uid:
                    user = User.objects.filter(pk=uid).first()

            api_key = ApiKey(
                id=kid,
                provider=provider,
                name=row["name"] or "",
                key_hash=row["key_hash"],
                key_value=row["key_value"] or "",
                key_prefix=row["key_prefix"] or "",
                is_active=bool(row["is_active"]),
                expires_at=_epoch_to_dt(row["expires_at"]),
                rate_limit_per_minute=row["rate_limit_per_minute"],
                daily_limit_usd=_to_decimal(row["daily_limit_usd"]) if row["daily_limit_usd"] else None,
                total_requests=row["total_requests"] or 0,
                total_cost_usd=_to_decimal(row["total_cost_usd"]),
                user=user,
                tags=row["tags"] or "[]",
            )
            api_key.save()
            ts_fields: dict = {}
            if row["created_at"]:
                ts_fields["created_at"] = _epoch_to_dt(row["created_at"])
            if row["last_used_at"]:
                ts_fields["last_used_at"] = _epoch_to_dt(row["last_used_at"])
            if ts_fields:
                ApiKey.objects.filter(pk=kid).update(**ts_fields)

            stats["api_keys"]["created"] += 1

    def _import_transactions(self, conn: sqlite3.Connection, stats: dict, dry_run: bool) -> None:
        rows = conn.execute("SELECT * FROM transactions ORDER BY id ASC").fetchall()
        self.stdout.write(f"Importing {len(rows)} transactions…")

        for row in rows:
            user = None
            uid = _to_uuid(row["user_id"])
            if uid:
                user = User.objects.filter(pk=uid).first()

            if user is None:
                self.stdout.write(self.style.WARNING(f"  Transaction {row['id']}: user not found, skipping."))
                stats["transactions"]["skipped"] += 1
                continue

            operator = None
            if row["operator_id"]:
                oid = _to_uuid(row["operator_id"])
                if oid:
                    operator = User.objects.filter(pk=oid).first()

            txn = Transaction(
                user=user,
                type=row["type"],
                amount=_to_decimal(row["amount"]),
                balance_before=_to_decimal(row["balance_before"]),
                balance_after=_to_decimal(row["balance_after"]),
                description=row["description"] or "",
                operator=operator,
                reference_type=row["reference_type"] or "",
                reference_id=row["reference_id"] or "",
            )
            txn.save()
            if row["created_at"]:
                Transaction.objects.filter(pk=txn.pk).update(
                    created_at=_epoch_to_dt(row["created_at"])
                )

            stats["transactions"]["created"] += 1

    def _import_provider_keys(self, conn: sqlite3.Connection, stats: dict, dry_run: bool) -> None:
        rows = conn.execute("SELECT * FROM provider_keys").fetchall()
        self.stdout.write(f"Importing {len(rows)} provider_keys…")

        for row in rows:
            kid = _to_uuid(row["id"])
            if kid is None:
                stats["provider_keys"]["skipped"] += 1
                continue

            if ProviderKey.objects.filter(pk=kid).exists():
                stats["provider_keys"]["skipped"] += 1
                continue

            provider = None
            pid = _to_uuid(row["provider_id"])
            if pid:
                provider = Provider.objects.filter(pk=pid).first()

            if provider is None:
                self.stdout.write(self.style.WARNING(f"  ProviderKey {row['id']}: provider not found, skipping."))
                stats["provider_keys"]["skipped"] += 1
                continue

            pk_obj = ProviderKey(
                id=kid,
                provider=provider,
                name=row["name"] or "",
                api_key=row["api_key"],
                is_active=bool(row["is_active"]),
                in_cooldown=bool(row["in_cooldown"]),
                cooldown_until=_epoch_to_dt(row["cooldown_until"]),
                total_requests=row["total_requests"] or 0,
                total_errors=row["total_errors"] or 0,
                last_used_at=_epoch_to_dt(row["last_used_at"]),
                last_error_at=_epoch_to_dt(row["last_error_at"]),
                last_error=row["last_error"] or "",
                weight=row["weight"] if row["weight"] is not None else 100,
                notes=row["notes"] or "",
            )
            pk_obj.save()
            if row["created_at"]:
                ProviderKey.objects.filter(pk=kid).update(
                    created_at=_epoch_to_dt(row["created_at"])
                )

            stats["provider_keys"]["created"] += 1
