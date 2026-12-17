"""Permission-aware Linux CPU-affinity operations."""

import json
import math
import os
import shutil
import sys

import psutil


class ProcessAffinityIdentityChanged(Exception):
    """Raised when a process identity or CPU mask changed while editing it."""


class ProcessAffinityManager:
    def _verified_process(self, pid: int, expected_started_at: float) -> psutil.Process:
        if expected_started_at <= 0:
            raise ProcessAffinityIdentityChanged("The process start time could not be verified.")
        process = psutil.Process(int(pid))
        if not math.isclose(
            process.create_time(), expected_started_at, rel_tol=0.0, abs_tol=0.01
        ):
            raise ProcessAffinityIdentityChanged("The PID now belongs to a different process.")
        return process

    def current_affinity(self, pid: int, expected_started_at: float) -> tuple[int, ...]:
        process = self._verified_process(pid, expected_started_at)
        return tuple(sorted(int(cpu) for cpu in process.cpu_affinity()))

    @staticmethod
    def available_cpus(current_affinity: tuple[int, ...]) -> tuple[int, ...]:
        try:
            available = set(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            available = set(range(psutil.cpu_count(logical=True) or 1))
        available.update(current_affinity)
        if not available:
            available.update(range(psutil.cpu_count(logical=True) or 1))
        return tuple(sorted(int(cpu) for cpu in available))

    def set_affinity(
        self,
        pid: int,
        expected_started_at: float,
        expected_affinity: tuple[int, ...],
        target_affinity: tuple[int, ...],
    ) -> None:
        target = tuple(sorted(set(int(cpu) for cpu in target_affinity)))
        if not target or any(cpu < 0 for cpu in target):
            raise ValueError("Select at least one valid CPU.")

        process = self._verified_process(pid, expected_started_at)
        current = tuple(sorted(int(cpu) for cpu in process.cpu_affinity()))
        if current != tuple(sorted(expected_affinity)):
            raise ProcessAffinityIdentityChanged(
                "The CPU affinity changed after this row was loaded. Refresh and try again."
            )
        if current != target:
            process.cpu_affinity(list(target))

    def privileged_set_command(
        self,
        pid: int,
        expected_started_at: float,
        expected_affinity: tuple[int, ...],
        target_affinity: tuple[int, ...],
    ) -> list[str] | None:
        pkexec = shutil.which("pkexec")
        if pkexec is None:
            return None

        helper = (
            "import json, math, sys, psutil; "
            "pid=int(sys.argv[1]); started=float(sys.argv[2]); "
            "old=tuple(sorted(int(x) for x in json.loads(sys.argv[3]))); "
            "new=tuple(sorted(set(int(x) for x in json.loads(sys.argv[4])))); "
            "sys.exit(5) if not new or any(x < 0 for x in new) else None; "
            "p=psutil.Process(pid); "
            "sys.exit(3) if not math.isclose(p.create_time(), started, rel_tol=0.0, abs_tol=0.01) else None; "
            "sys.exit(4) if tuple(sorted(p.cpu_affinity())) != old else None; "
            "p.cpu_affinity(list(new))"
        )
        return [
            pkexec,
            sys.executable,
            "-c",
            helper,
            str(int(pid)),
            repr(float(expected_started_at)),
            json.dumps(list(expected_affinity)),
            json.dumps(list(target_affinity)),
        ]
