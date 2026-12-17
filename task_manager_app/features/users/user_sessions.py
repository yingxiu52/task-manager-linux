"""Read and safely end systemd-logind user sessions."""

from __future__ import annotations

from dataclasses import dataclass
import getpass
import os
import re
import shutil
import subprocess
import time


@dataclass(frozen=True, slots=True)
class LoginSession:
    session_id: str
    username: str
    seat: str = ""
    terminal: str = ""
    is_current: bool = False

    @property
    def label(self) -> str:
        location = ", ".join(value for value in (self.seat, self.terminal) if value)
        return f"Session {self.session_id}" + (f" · {location}" if location else "")


class SessionControlError(RuntimeError):
    """Raised when a session is unsafe to end or logind rejects the action."""


_CACHE_SECONDS = 3.0
_cached_at = 0.0
_cached_sessions: list[LoginSession] = []
_cached_error: str | None = None


def read_logind_sessions(force: bool = False) -> tuple[list[LoginSession], str | None]:
    """Read session IDs from loginctl, caching the lightweight list briefly."""
    global _cached_at, _cached_sessions, _cached_error
    now = time.monotonic()
    if not force and now - _cached_at < _CACHE_SECONDS:
        return list(_cached_sessions), _cached_error

    loginctl = shutil.which("loginctl")
    if not loginctl:
        _cached_sessions, _cached_error = [], "systemd-logind (loginctl) is unavailable."
    else:
        try:
            result = subprocess.run(
                [loginctl, "list-sessions", "--no-legend", "--no-pager"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if result.returncode != 0:
                _cached_sessions = []
                _cached_error = result.stderr.strip() or "Could not read sessions from systemd-logind."
            else:
                current_id = os.environ.get("XDG_SESSION_ID", "")
                current_user = getpass.getuser()
                sessions = []
                for line in result.stdout.splitlines():
                    fields = line.split()
                    if len(fields) < 3:
                        continue
                    session_id, _uid, username = fields[:3]
                    seat = fields[3] if len(fields) > 3 and fields[3] != "-" else ""
                    terminal = fields[4] if len(fields) > 4 and fields[4] != "-" else ""
                    is_current = (
                        session_id == current_id
                        if current_id
                        else username == current_user
                    )
                    sessions.append(LoginSession(
                        session_id=session_id,
                        username=username,
                        seat=seat,
                        terminal=terminal,
                        is_current=is_current,
                    ))
                _cached_sessions, _cached_error = sessions, None
        except (OSError, subprocess.SubprocessError) as error:
            _cached_sessions = []
            _cached_error = str(error)

    _cached_at = now
    return list(_cached_sessions), _cached_error


def end_logind_session(session_id: str, expected_username: str) -> None:
    """End one confirmed non-current session without requesting elevated access."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", session_id) or session_id.startswith("-"):
        raise SessionControlError("The selected session ID is invalid.")

    current_id = os.environ.get("XDG_SESSION_ID", "")
    if current_id and session_id == current_id:
        raise SessionControlError("The current desktop session is protected.")
    if not current_id and expected_username == getpass.getuser():
        raise SessionControlError(
            "The current user's session is protected because Ubuntu did not identify the active session ID."
        )

    sessions, error = read_logind_sessions(force=True)
    if error:
        raise SessionControlError(error)
    selected = next((session for session in sessions if session.session_id == session_id), None)
    if selected is None:
        raise SessionControlError("That session has ended or is no longer available.")
    if selected.username != expected_username:
        raise SessionControlError("The session owner changed; refresh the Users page and try again.")
    if selected.is_current:
        raise SessionControlError("The current desktop session is protected.")

    loginctl = shutil.which("loginctl")
    if not loginctl:
        raise SessionControlError("systemd-logind (loginctl) is unavailable.")
    try:
        result = subprocess.run(
            [loginctl, "terminate-session", session_id],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise SessionControlError(str(error)) from error
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise SessionControlError(
            message or "systemd-logind denied the request. No privilege escalation was attempted."
        )
