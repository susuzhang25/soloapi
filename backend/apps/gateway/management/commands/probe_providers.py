"""Periodic health probe that pings every enabled provider to warm the circuit breaker.

Runs continuously in its own process. Each cycle iterates all enabled providers,
sends a lightweight "Hi" test request, and records latency or failure via the
existing :class:`HealthService`. This keeps provider health state pre-warmed so
the routing layer can skip unhealthy providers before a real request is wasted.
"""

import signal
import time

import httpx
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from gateway.models import Provider
from gateway.services.error_utils import classify_upstream_error
from gateway.services.health import HealthService
from gateway.services.key_pool import KeyPool


class Command(BaseCommand):
    help = _("Continuously probe enabled providers and update health state")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.should_stop = False

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval",
            type=int,
            default=60,
            help=_("Seconds between full probe cycles (default: 60)"),
        )
        parser.add_argument(
            "--timeout",
            type=int,
            default=10,
            help=_("Per-provider HTTP timeout in seconds (default: 10)"),
        )
        parser.add_argument(
            "--max-cycles",
            type=int,
            default=0,
            help=_("Exit after N cycles (0 = unlimited)"),
        )

    def handle(self, *args, **options):
        interval = options["interval"]
        timeout = options["timeout"]
        max_cycles = options["max_cycles"]

        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

        self.stdout.write(
            self.style.SUCCESS(
                f"Provider health probe started (interval={interval}s, timeout={timeout}s)"
            )
        )

        cycle = 0
        while not self.should_stop:
            cycle_start = time.time()
            cycle += 1

            try:
                results = self._probe_all(timeout)
                self._print_results(results)
            except Exception as exc:
                self.stdout.write(self.style.ERROR(f"Probe cycle #{cycle} failed: {exc}"))

            if max_cycles > 0 and cycle >= max_cycles:
                self.stdout.write(f"Reached max cycles ({max_cycles}), stopping.")
                break

            elapsed = time.time() - cycle_start
            sleep_time = max(0, interval - elapsed)
            if sleep_time > 0 and not self.should_stop:
                time.sleep(sleep_time)

        self.stdout.write(self.style.SUCCESS(f"Probe stopped after {cycle} cycle(s)."))

    def _probe_all(self, timeout: int) -> list[dict]:
        providers = list(
            Provider.objects.filter(is_enabled=True).only(
                "id", "name", "provider_type", "base_url",
                "api_key", "api_key_header",
                "openai_url", "anthropic_url", "config",
                "supported_models", "default_model",
            )
        )
        results = []
        for p in providers:
            results.append(self._probe_one(p, timeout))
        return results

    def _probe_one(self, provider, timeout: int) -> dict:  # noqa: C901
        from gateway.proxy import _select_protocol_and_url

        pid = str(provider.id)
        pool_key = KeyPool.get_key(pid)
        api_key_value = (pool_key.api_key if pool_key else None) or provider.api_key
        if not api_key_value:
            return {"name": provider.name, "ok": False, "status": None, "latency_ms": 0, "error": "no API key"}

        protocol, url = _select_protocol_and_url(provider, "openai")
        if not url:
            return {"name": provider.name, "ok": False, "status": None, "latency_ms": 0, "error": "no URL"}

        if protocol == "anthropic":
            headers = {
                "x-api-key": api_key_value,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
            models = provider.supported_models or []
            default = provider.default_model or ""
            test_model = models[0] if models else default
            body = {"model": test_model, "max_tokens": 1, "messages": [{"role": "user", "content": "Hi"}]}
        else:
            key_header = provider.api_key_header or "Authorization"
            key_val = f"Bearer {api_key_value}" if key_header.lower() == "authorization" else api_key_value
            headers = {key_header: key_val, "content-type": "application/json"}
            models = provider.supported_models or []
            default = provider.default_model or ""
            test_model = models[0] if models else default
            body = {
                "model": test_model,
                "messages": [{"role": "user", "content": "Hi"}],
                "max_tokens": 1,
                "stream": False,
            }

        t0 = time.time()
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=timeout)
            latency_ms = int((time.time() - t0) * 1000)

            if resp.status_code < 400:
                HealthService.record_success(pid, latency_ms)
                return {"name": provider.name, "ok": True, "status": resp.status_code, "latency_ms": latency_ms, "error": ""}
            else:
                error_text = ""
                try:
                    error_text = str(resp.json())[:200]
                except Exception:
                    error_text = resp.text[:200]
                decision = classify_upstream_error(resp.status_code, error_text)
                HealthService.record_failure(
                    pid,
                    error_text,
                    force_circuit_break=decision.force_circuit_break,
                )
                return {"name": provider.name, "ok": False, "status": resp.status_code, "latency_ms": latency_ms, "error": error_text}
        except Exception as exc:
            latency_ms = int((time.time() - t0) * 1000)
            error_text = str(exc)[:200]
            HealthService.record_failure(pid, error_text, force_circuit_break=False)
            return {"name": provider.name, "ok": False, "status": None, "latency_ms": latency_ms, "error": error_text}

    def _print_results(self, results: list[dict]):
        ok = sum(1 for r in results if r["ok"])
        total = len(results)
        timestamp = timezone.now().strftime("%H:%M:%S")

        if total == 0:
            self.stdout.write(f"[{timestamp}] No enabled providers to probe.")
            return

        parts = [f"[{timestamp}] {ok}/{total} healthy"]
        for r in results:
            icon = "+" if r["ok"] else "-"
            status = f"HTTP {r['status']}" if r["status"] else "ERR"
            parts.append(f"  {icon} {r['name']} {r['latency_ms']}ms {status}")
            if r["error"]:
                parts.append(f"    ({r['error'][:100]})")
        self.stdout.write("\n".join(parts))

    def _signal_handler(self, signum, frame):
        self.stdout.write(self.style.WARNING("\nShutting down probe..."))
        self.should_stop = True
