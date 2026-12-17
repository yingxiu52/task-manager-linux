"""Prepare guarded core-dump commands for Linux processes."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os
import re
import shutil

import psutil

from ...core.monitor import ProcessRecord


class CoreDumpError(RuntimeError):
    """Raised when a dump cannot be prepared or the required tool is absent."""


def prepare_core_dump(record: ProcessRecord, directory: Path) -> tuple[list[str], Path]:
    """Return a gcore command and its expected output path without running it."""
    if os.name != "posix" or not Path("/proc").is_dir():
        raise CoreDumpError("Core dumps through gcore are supported only on Linux.")
    gcore = shutil.which("gcore")
    if not gcore:
        raise CoreDumpError("gcore is not installed. It is provided by the gdb package.")
    if record.pid == os.getpid():
        raise CoreDumpError("Task Manager cannot dump its own process.")
    if record.started_at <= 0:
        raise CoreDumpError("The process start time is unavailable, so its PID cannot be verified safely.")
    if not directory.is_dir() or not os.access(directory, os.W_OK):
        raise CoreDumpError("The selected directory does not exist or is not writable.")

    try:
        process = psutil.Process(record.pid)
        if abs(process.create_time() - record.started_at) > 0.01:
            raise CoreDumpError("The PID now belongs to a different process.")
    except psutil.NoSuchProcess as error:
        raise CoreDumpError("The process has already exited.") from error
    except psutil.AccessDenied as error:
        raise CoreDumpError("Linux denied access to verify this process.") from error

    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", record.name).strip("._") or "process"
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    prefix = directory / f"core.{safe_name}.{record.pid}.{timestamp}"
    output_path = Path(f"{prefix}.{record.pid}")
    return [gcore, "-o", str(prefix), str(record.pid)], output_path
