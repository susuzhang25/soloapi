import time

from django.core.management.base import BaseCommand
from django.utils import timezone
from gateway.models import BackupPlan, GatewaySettings
from gateway.services.backup import backup_is_due, create_backup, next_backup_at, run_due_backup_plans


class Command(BaseCommand):
    help = "Run scheduled database backups and optionally upload them to Cloudflare R2."

    def add_arguments(self, parser):
        parser.add_argument(
            "--continuous",
            action="store_true",
            help="Keep running and check backup due time repeatedly.",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=300,
            help="Seconds between checks in continuous mode (default: 300).",
        )
        parser.add_argument(
            "--once",
            action="store_true",
            help="Run one due check and exit.",
        )

    def handle(self, *args, **options):
        continuous = bool(options["continuous"])
        interval = max(30, int(options["interval"]))
        if not continuous:
            self._check_once()
            return

        self.stdout.write(self.style.SUCCESS(f"Auto backup scheduler started (interval={interval}s)"))
        try:
            while True:
                self._check_once()
                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("\nShutting down auto backup scheduler..."))

    def _check_once(self) -> None:
        plan_results = run_due_backup_plans()
        for plan, result in plan_results:
            remote = (
                result.get("remote_key")
                if result.get("remote_uploaded")
                else result.get("remote_error") or "local only"
            )
            self.stdout.write(
                self.style.SUCCESS(
                    f"[{timezone.now().isoformat()}] Backup plan created: {plan.name} "
                    f"{result['filename']} remote={remote}"
                )
            )
        if BackupPlan.objects.exists():
            if not plan_results:
                self.stdout.write(f"[{timezone.now().isoformat()}] Backup plans not due.")
            return

        gateway_settings = GatewaySettings.load()
        if not gateway_settings.backup_auto_enabled:
            if not plan_results:
                self.stdout.write(f"[{timezone.now().isoformat()}] Auto backup disabled.")
            return
        if not backup_is_due(gateway_settings):
            next_at = next_backup_at(gateway_settings)
            self.stdout.write(f"[{timezone.now().isoformat()}] Backup not due. next={next_at or '-'}")
            return

        result = create_backup(reason="自动备份")
        remote = (
            result.get("remote_key") if result.get("remote_uploaded") else result.get("remote_error") or "local only"
        )
        self.stdout.write(
            self.style.SUCCESS(f"[{timezone.now().isoformat()}] Backup created: {result['filename']} remote={remote}")
        )
