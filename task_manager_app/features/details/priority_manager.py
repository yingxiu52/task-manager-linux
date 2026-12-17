"""Permission-aware Linux process nice-value changes."""

import math
import shutil
import sys

import psutil


class ProcessPriorityIdentityChanged(Exception):
    """Raised when a PID or priority changed after it was displayed."""


class ProcessPriorityManager:
    MIN_NICE = -20
    MAX_NICE = 19

    def _verified_process(self, pid: int, expected_started_at: float) -> psutil.Process:
        if expected_started_at <= 0:
            raise ProcessPriorityIdentityChanged("The process start time could not be verified.")
        process = psutil.Process(int(pid))
        if not math.isclose(
            process.create_time(), expected_started_at, rel_tol=0.0, abs_tol=0.01
        ):
            raise ProcessPriorityIdentityChanged("The PID now belongs to a different process.")
        return process

    def set_priority(
        self,
        pid: int,
        expected_started_at: float,
        expected_nice: int,
        target_nice: int,
    ) -> None:
        if not self.MIN_NICE <= target_nice <= self.MAX_NICE:
            raise ValueError("Linux nice must be between -20 and 19.")

        process = self._verified_process(pid, expected_started_at)
        current_nice = int(process.nice())
        if current_nice != expected_nice:
            raise ProcessPriorityIdentityChanged(
                "The process priority changed after this row was loaded. Refresh and try again."
            )
        if current_nice != target_nice:
            process.nice(target_nice)

    def privileged_set_command(
        self,
        pid: int,
        expected_started_at: float,
        expected_nice: int,
        target_nice: int,
    ) -> list[str] | None:
        pkexec = shutil.which("pkexec")
        if pkexec is None:
            return None

        helper = (
            "import math, sys, psutil; "
            "pid=int(sys.argv[1]); started=float(sys.argv[2]); "
            "old=int(sys.argv[3]); new=int(sys.argv[4]); "
            "sys.exit(5) if not -20 <= new <= 19 else None; "
            "p=psutil.Process(pid); "
            "sys.exit(3) if not math.isclose(p.create_time(), started, rel_tol=0.0, abs_tol=0.01) else None; "
            "sys.exit(4) if int(p.nice()) != old else None; "
            "p.nice(new)"
        )
        return [
            pkexec,
            sys.executable,
            "-c",
            helper,
            str(int(pid)),
            repr(float(expected_started_at)),
            str(int(expected_nice)),
            str(int(target_nice)),
        ]
