"""Persistent per-process resource history, grouped by process name."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import time

from ...core.monitor import ProcessRecord


@dataclass(slots=True)
class AppUsage:
    name: str
    cpu_time_seconds: float = 0.0
    disk_read_bytes: int = 0
    disk_write_bytes: int = 0
    last_seen: float = 0.0


class AppHistoryStore:
    """Accumulate usage deltas while process monitoring is active."""

    PERSIST_INTERVAL_SECONDS = 10.0
    PROCESS_RETENTION_SECONDS = 30 * 24 * 60 * 60

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (
            Path.home() / ".local" / "share" / "task-manager" / "app_history.json"
        )
        self.apps: dict[str, AppUsage] = {}
        self.process_baselines: dict[str, dict[str, float | int | None]] = {}
        self._last_saved = 0.0
        self._dirty = False
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for key, item in data.get("apps", {}).items():
                self.apps[key] = AppUsage(
                    name=str(item.get("name", key)),
                    cpu_time_seconds=max(float(item.get("cpu_time_seconds", 0)), 0),
                    disk_read_bytes=max(int(item.get("disk_read_bytes", 0)), 0),
                    disk_write_bytes=max(int(item.get("disk_write_bytes", 0)), 0),
                    last_seen=max(float(item.get("last_seen", 0)), 0),
                )
            self.process_baselines = {
                str(key): value
                for key, value in data.get("processes", {}).items()
                if isinstance(value, dict)
            }
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            self.apps = {}
            self.process_baselines = {}

    def update(self, processes: list[ProcessRecord]) -> None:
        now = time.time()
        for process in processes:
            identity = f"{process.pid}:{process.started_at:.3f}"
            app_key = process.name.casefold()
            app = self.apps.setdefault(app_key, AppUsage(name=process.name))
            app.last_seen = now

            previous = self.process_baselines.get(identity)
            if previous:
                old_cpu = float(previous.get("cpu", process.cpu_time_seconds) or 0)
                app.cpu_time_seconds += max(process.cpu_time_seconds - old_cpu, 0.0)
                self._add_disk_delta(app, "read", previous.get("read"), process.disk_read_bytes)
                self._add_disk_delta(app, "write", previous.get("write"), process.disk_write_bytes)

            self.process_baselines[identity] = {
                "name": process.name,
                "cpu": process.cpu_time_seconds,
                "read": process.disk_read_bytes,
                "write": process.disk_write_bytes,
                "last_seen": now,
            }
            self._dirty = True

        stale_before = now - self.PROCESS_RETENTION_SECONDS
        stale_keys = [
            key for key, value in self.process_baselines.items()
            if float(value.get("last_seen", 0) or 0) < stale_before
        ]
        for key in stale_keys:
            del self.process_baselines[key]
            self._dirty = True

        if self._dirty and now - self._last_saved >= self.PERSIST_INTERVAL_SECONDS:
            self.save()

    @staticmethod
    def _add_disk_delta(
        app: AppUsage,
        direction: str,
        previous: float | int | None,
        current: int | None,
    ) -> None:
        if previous is None or current is None:
            return
        delta = max(int(current) - int(previous), 0)
        if direction == "read":
            app.disk_read_bytes += delta
        else:
            app.disk_write_bytes += delta

    def clear(self) -> None:
        self.apps.clear()
        self.process_baselines.clear()
        self._dirty = True
        self.save()

    def save(self) -> None:
        payload = {
            "apps": {
                key: {
                    "name": app.name,
                    "cpu_time_seconds": app.cpu_time_seconds,
                    "disk_read_bytes": app.disk_read_bytes,
                    "disk_write_bytes": app.disk_write_bytes,
                    "last_seen": app.last_seen,
                }
                for key, app in self.apps.items()
            },
            "processes": self.process_baselines,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = self.path.with_suffix(".tmp")
            temporary_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temporary_path.replace(self.path)
            self._dirty = False
            self._last_saved = time.time()
        except OSError:
            # Keep in-memory history usable if the data directory is read-only.
            pass


def format_duration(seconds: float) -> str:
    total = max(int(seconds), 0)
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"
