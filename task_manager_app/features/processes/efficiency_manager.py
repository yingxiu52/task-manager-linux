"""Manage reversible, per-process low-priority mode."""

import json
import math
import shutil
import sys

import psutil
from PySide6.QtCore import QSettings


class ProcessPriorityChanged(Exception):
    """Raised when a process identity or priority changed outside this app."""


class EfficiencyModeUnavailable(Exception):
    """Raised when the requested priority change cannot be safely reversed."""


class ProcessEfficiencyManager:
    SETTINGS_KEY = "processes/efficiency_states"
    LOW_PRIORITY_NICE = 10

    def __init__(self) -> None:
        self._settings = QSettings()
        self._states: dict[str, dict] = {}
        self._load()

    @staticmethod
    def _key(pid: int, started_at: float) -> str:
        return f"{int(pid)}:{float(started_at):.2f}"

    def _load(self) -> None:
        raw = self._settings.value(self.SETTINGS_KEY, "[]")
        try:
            values = json.loads(str(raw))
            for value in values:
                pid = int(value["pid"])
                started_at = float(value["started_at"])
                original_nice = int(value["original_nice"])
                applied_nice = int(value["applied_nice"])
                if pid > 0 and started_at > 0 and -20 <= original_nice <= 19 and -20 <= applied_nice <= 19:
                    self._states[self._key(pid, started_at)] = {
                        "pid": pid,
                        "started_at": started_at,
                        "original_nice": original_nice,
                        "applied_nice": applied_nice,
                    }
        except (TypeError, ValueError, KeyError, json.JSONDecodeError):
            self._states.clear()

    def _save(self) -> None:
        self._settings.setValue(self.SETTINGS_KEY, json.dumps(list(self._states.values())))
        self._settings.sync()

    def is_enabled(self, pid: int, started_at: float) -> bool:
        return self._key(pid, started_at) in self._states

    def _verified_process(self, pid: int, expected_started_at: float) -> psutil.Process:
        if expected_started_at <= 0:
            raise ProcessPriorityChanged("The process start time could not be verified.")
        process = psutil.Process(int(pid))
        actual_started_at = process.create_time()
        if not math.isclose(actual_started_at, expected_started_at, rel_tol=0.0, abs_tol=0.01):
            raise ProcessPriorityChanged("The PID now belongs to a different process.")
        return process

    def enable(self, pid: int, started_at: float) -> int:
        key = self._key(pid, started_at)
        if key in self._states:
            return int(self._states[key]["applied_nice"])

        process = self._verified_process(pid, started_at)
        original_nice = int(process.nice())
        applied_nice = max(original_nice, self.LOW_PRIORITY_NICE)
        if applied_nice != original_nice and shutil.which("pkexec") is None:
            raise EfficiencyModeUnavailable(
                "pkexec is unavailable, so this system cannot restore the original priority later."
            )
        if applied_nice != original_nice:
            process.nice(applied_nice)

        self._states[key] = {
            "pid": int(pid),
            "started_at": float(started_at),
            "original_nice": original_nice,
            "applied_nice": applied_nice,
        }
        self._save()
        return applied_nice

    def disable(self, pid: int, started_at: float) -> None:
        key = self._key(pid, started_at)
        state = self._states.get(key)
        if state is None:
            return

        process = self._verified_process(pid, started_at)
        current_nice = int(process.nice())
        if current_nice != int(state["applied_nice"]):
            self._states.pop(key, None)
            self._save()
            raise ProcessPriorityChanged(
                "The process priority changed outside Task Manager, so it was left unchanged."
            )

        process.nice(int(state["original_nice"]))
        self._states.pop(key, None)
        self._save()

    def forget_restored(self, pid: int, started_at: float) -> None:
        """Forget a state after the privileged helper restored the priority."""
        if self._states.pop(self._key(pid, started_at), None) is not None:
            self._save()

    def prune_finished(self) -> None:
        changed = False
        for key, state in list(self._states.items()):
            try:
                process = self._verified_process(state["pid"], state["started_at"])
                process.status()
            except psutil.NoSuchProcess:
                self._states.pop(key, None)
                changed = True
            except ProcessPriorityChanged:
                self._states.pop(key, None)
                changed = True
            except (psutil.AccessDenied, OSError):
                continue
        if changed:
            self._save()

    def privileged_restore_command(self, pid: int, started_at: float) -> list[str] | None:
        state = self._states.get(self._key(pid, started_at))
        pkexec = shutil.which("pkexec")
        if state is None or pkexec is None:
            return None

        helper = (
            "import math, sys, psutil; "
            "pid=int(sys.argv[1]); expected=float(sys.argv[2]); "
            "applied=int(sys.argv[3]); target=int(sys.argv[4]); "
            "p=psutil.Process(pid); "
            "sys.exit(3) if not math.isclose(p.create_time(), expected, rel_tol=0.0, abs_tol=0.01) else None; "
            "sys.exit(4) if int(p.nice()) != applied else None; "
            "p.nice(target)"
        )
        return [
            pkexec,
            sys.executable,
            "-c",
            helper,
            str(int(pid)),
            repr(float(started_at)),
            str(int(state["applied_nice"])),
            str(int(state["original_nice"])),
        ]
