"""Metrics service: async background log writer to avoid blocking request handlers."""
import queue
import threading
import uuid
from typing import Any

from django.utils import timezone

# In-memory queue for async DB writes
_log_queue: queue.Queue = queue.Queue(maxsize=10_000)
_dropped_count = 0
_writer_thread: threading.Thread | None = None
_stop_event = threading.Event()


def _writer_loop() -> None:
    """Background thread: drain the queue and bulk-insert into DB."""
    from gateway.models import RequestLog

    while not _stop_event.is_set():
        batch: list[dict] = []
        try:
            # Block up to 1 second waiting for the first item
            item = _log_queue.get(timeout=1.0)
            batch.append(item)
        except queue.Empty:
            continue

        # Drain any additional items that arrived while we were waiting
        while not _log_queue.empty() and len(batch) < 200:
            try:
                batch.append(_log_queue.get_nowait())
            except queue.Empty:
                break

        if not batch:
            continue

        try:
            RequestLog.objects.bulk_create(
                [RequestLog(**item) for item in batch],
                ignore_conflicts=True,
            )
        except Exception as exc:
            # Log to stderr — structlog may not be available in all contexts
            import sys
            print(f"[metrics] bulk_create failed: {exc}", file=sys.stderr)

    # Flush remaining items on shutdown
    remaining: list[dict] = []
    while not _log_queue.empty():
        try:
            remaining.append(_log_queue.get_nowait())
        except queue.Empty:
            break
    if remaining:
        try:
            from gateway.models import RequestLog
            RequestLog.objects.bulk_create(
                [RequestLog(**item) for item in remaining],
                ignore_conflicts=True,
            )
        except Exception:
            pass


def start_writer() -> None:
    """Start the background writer thread (call once at app startup)."""
    global _writer_thread
    if _writer_thread is not None and _writer_thread.is_alive():
        return
    _stop_event.clear()
    _writer_thread = threading.Thread(target=_writer_loop, daemon=True, name="metrics-writer")
    _writer_thread.start()


def stop_writer() -> None:
    """Signal the writer to stop and wait for it to flush."""
    _stop_event.set()
    if _writer_thread is not None:
        _writer_thread.join(timeout=5)


class MetricsService:
    @classmethod
    def record(cls, **kwargs: Any) -> None:
        """Enqueue a log record for async DB write. Non-blocking."""
        global _dropped_count
        if "request_id" not in kwargs:
            kwargs["request_id"] = str(uuid.uuid4())
        try:
            _log_queue.put_nowait(kwargs)
        except queue.Full:
            _dropped_count += 1
            if _dropped_count == 1 or _dropped_count % 100 == 0:
                import sys
                print(
                    f"[metrics] queue full, dropped {_dropped_count} records total",
                    file=sys.stderr,
                )

    @classmethod
    def create_log(cls, **kwargs: Any) -> None:
        """Alias kept for backward compatibility."""
        cls.record(**kwargs)

    @classmethod
    def get_dashboard_stats(cls) -> dict:
        from django.db.models import Sum, Avg
        from gateway.models import RequestLog

        today = timezone.now().date()
        today_start = timezone.make_aware(
            timezone.datetime.combine(today, timezone.datetime.min.time())
        )
        today_logs = RequestLog.objects.filter(created_at__gte=today_start)
        agg = today_logs.aggregate(
            total_cost=Sum("total_cost_usd"),
            total_input=Sum("input_tokens"),
            total_output=Sum("output_tokens"),
        )
        return {
            "today_requests": today_logs.count(),
            "today_cost": agg["total_cost"] or 0,
            "today_tokens": (agg["total_input"] or 0) + (agg["total_output"] or 0),
        }
