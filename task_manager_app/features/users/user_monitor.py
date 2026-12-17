"""Aggregate active login sessions and process usage by account."""

from collections import defaultdict
from dataclasses import dataclass
import getpass

import psutil

from ...core.monitor import ProcessRecord
from .user_sessions import LoginSession, read_logind_sessions


@dataclass(slots=True)
class UserSnapshot:
    username: str
    status: str
    cpu_percent: float
    memory_bytes: int
    disk_rate: float | None
    process_count: int
    session_count: int
    session_text: str
    is_current_user: bool
    login_sessions: list[LoginSession]


def sample_users(processes: list[ProcessRecord]) -> list[UserSnapshot]:
    """Return signed-in accounts plus the current account as a fallback."""
    sessions_by_user: dict[str, list[object]] = defaultdict(list)
    try:
        sessions = psutil.users()
    except (psutil.Error, OSError):
        sessions = []

    for session in sessions:
        username = getattr(session, "name", None) or getattr(session, "user", None)
        if username:
            sessions_by_user[str(username)].append(session)

    login_sessions, _session_error = read_logind_sessions()
    login_sessions_by_user: dict[str, list[LoginSession]] = defaultdict(list)
    for session in login_sessions:
        login_sessions_by_user[session.username].append(session)

    processes_by_user: dict[str, list[ProcessRecord]] = defaultdict(list)
    for process in processes:
        processes_by_user[process.username].append(process)

    current_user = getpass.getuser()
    usernames = set(sessions_by_user) | set(login_sessions_by_user)
    usernames.add(current_user)
    snapshots: list[UserSnapshot] = []

    for username in sorted(usernames, key=str.casefold):
        user_sessions = sessions_by_user.get(username, [])
        managed_sessions = login_sessions_by_user.get(username, [])
        user_processes = processes_by_user.get(username, [])
        session_parts = set()
        if managed_sessions:
            session_parts.update(session.label for session in managed_sessions)
        else:
            for session in user_sessions:
                terminal = getattr(session, "terminal", None)
                host = getattr(session, "host", None)
                if terminal and host:
                    session_parts.add(f"{terminal} @ {host}")
                elif terminal or host:
                    session_parts.add(str(terminal or host))
        session_text = ", ".join(sorted(session_parts)) if session_parts else "—"
        is_current = username == current_user
        disk_rates = [
            process.disk_rate
            for process in user_processes
            if process.disk_rate is not None
        ]

        snapshots.append(UserSnapshot(
            username=username,
            status="Current session" if is_current else "Signed in",
            cpu_percent=sum(process.cpu_percent for process in user_processes),
            memory_bytes=sum(process.memory_bytes for process in user_processes),
            disk_rate=sum(disk_rates) if disk_rates else None,
            process_count=len(user_processes),
            session_count=len(managed_sessions) if managed_sessions else len(user_sessions),
            session_text=session_text,
            is_current_user=is_current,
            login_sessions=list(managed_sessions),
        ))

    return snapshots
