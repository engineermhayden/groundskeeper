"""Health probes for the workstation."""
import time
import tempfile
from dataclasses import dataclass
from django.conf import settings
from django.utils import timezone


@dataclass
class ComponentHealth:
    name: str
    status: str          # ok | warn | down
    latency_ms: int
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "latency_ms": self.latency_ms,
            "detail": self.detail,
        }


def _check_database() -> ComponentHealth:
    from django.db import connection

    start = time.monotonic()
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("database", "ok", ms, "PostgreSQL reachable")
    except Exception as exc:  # pragma: no cover - failure path
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("database", "down", ms, str(exc)[:200])


def _check_storage() -> ComponentHealth:
    start = time.monotonic()
    try:
        with tempfile.TemporaryFile(dir=settings.MEDIA_ROOT) as probe:
            probe.write(b"ok")
            probe.flush()
        return ComponentHealth("storage", "ok", int((time.monotonic() - start) * 1000), "Media folder writable")
    except OSError as exc:
        return ComponentHealth("storage", "down", 0, str(exc))


def system_health() -> dict:
    """Run all component probes and return a roll-up dict."""
    components = [
        _check_database(),
        _check_storage(),
    ]
    statuses = {c.status for c in components}
    if "down" in statuses:
        overall = "down"
    elif "warn" in statuses:
        overall = "warn"
    else:
        overall = "ok"
    return {
        "overall_status": overall,
        "checked_at": timezone.now().isoformat(),
        "components": {c.name: c.to_dict() for c in components},
    }
