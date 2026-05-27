"""Periodic task that expires stale pending recharge orders.

Runs continuously in its own process. Each cycle calls
``PackageGrantService.expire_pending_orders`` which batch-updates all
orders past their ``expires_at`` timestamp to ``expired`` status.
"""

import signal
import time

from django.core.management.base import BaseCommand

from gateway.services.credit import PackageGrantService


class Command(BaseCommand):
    help = "Periodically expire pending recharge orders"

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval",
            type=int,
            default=60,
            help="Seconds between expiration sweeps (default: 60)",
        )
        parser.add_argument(
            "--once",
            action="store_true",
            help="Run once and exit (no loop)",
        )

    def handle(self, *args, **options):
        interval = options["interval"]
        if options["once"]:
            count = PackageGrantService.expire_pending_orders()
            self.stdout.write(f"Expired {count} order(s)")
            return

        self.stdout.write(f"Starting order expiration loop (interval={interval}s)")
        stop = False

        def _signal_handler(signum, frame):
            nonlocal stop
            stop = True

        signal.signal(signal.SIGINT, _signal_handler)
        signal.signal(signal.SIGTERM, _signal_handler)

        while not stop:
            try:
                count = PackageGrantService.expire_pending_orders()
                if count:
                    self.stdout.write(f"Expired {count} order(s)")
            except Exception as exc:
                self.stderr.write(f"Error during expiration sweep: {exc}")
            for _ in range(interval):
                if stop:
                    break
                time.sleep(1)

        self.stdout.write("Stopped")
