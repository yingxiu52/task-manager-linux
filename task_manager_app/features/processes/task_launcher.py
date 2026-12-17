"""Launch a user-provided executable without invoking a shell."""

import shlex
import subprocess
from pathlib import Path


class TaskLaunchError(Exception):
    """Raised when a task command is empty, malformed, or cannot be started."""


def launch_task(command_text: str) -> int:
    try:
        arguments = shlex.split(command_text, posix=True)
    except ValueError as error:
        raise TaskLaunchError(f"Could not parse the command: {error}") from error

    if not arguments:
        raise TaskLaunchError("Enter an executable name and optional arguments.")

    try:
        process = subprocess.Popen(
            arguments,
            cwd=Path.home(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        raise TaskLaunchError(str(error)) from error
    return process.pid
