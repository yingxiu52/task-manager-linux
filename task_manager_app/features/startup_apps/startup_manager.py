"""Read and safely toggle XDG desktop-session autostart entries."""

from dataclasses import dataclass
import os
from pathlib import Path
import shutil


@dataclass(slots=True)
class StartupEntry:
    filename: str
    name: str
    command: str
    source_path: Path
    system_path: Path | None
    user_path: Path
    is_user_entry: bool
    has_system_entry: bool
    enabled: bool
    available: bool
    session_visible: bool
    publisher: str = ""


class StartupAppsManager:
    """Manage .desktop entries without changing system-owned files."""

    def __init__(self) -> None:
        config_home = os.environ.get("XDG_CONFIG_HOME")
        config_home_path = Path(config_home) if config_home else None
        if config_home_path is None or not config_home_path.is_absolute():
            config_home_path = Path.home() / ".config"
        self.user_autostart = config_home_path / "autostart"

        config_dirs = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
        self.system_autostart_dirs = [
            Path(directory) / "autostart"
            for directory in config_dirs.split(os.pathsep)
            if directory and Path(directory).is_absolute()
        ]
        current_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
        self.desktop_names = {
            name.casefold()
            for name in current_desktop.replace(":", ";").split(";")
            if name
        }

    def scan(self) -> list[StartupEntry]:
        system_files: dict[str, Path] = {}
        for directory in self.system_autostart_dirs:
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.desktop")):
                system_files.setdefault(path.name, path)

        user_files = {
            path.name: path
            for path in sorted(self.user_autostart.glob("*.desktop"))
        } if self.user_autostart.is_dir() else {}

        entries: list[StartupEntry] = []
        for filename in sorted(system_files.keys() | user_files.keys()):
            system_path = system_files.get(filename)
            user_path = user_files.get(filename)
            system_data = self._read_desktop_entry(system_path) if system_path else {}
            user_data = self._read_desktop_entry(user_path) if user_path else {}
            is_system_mask = (
                user_path is not None
                and system_path is not None
                and user_data.get("Hidden", "false").casefold() == "true"
            )
            state_data = user_data if user_path else system_data
            display_data = (
                {**system_data, **user_data}
                if is_system_mask else state_data
            )
            source_path = user_path or system_path
            if source_path is None:
                continue

            name = self._localized_name(display_data) or Path(filename).stem
            publisher = self._publisher(display_data)
            hidden = state_data.get("Hidden", "false").casefold() == "true"
            gnome_enabled = state_data.get("X-GNOME-Autostart-enabled", "true").casefold() != "false"
            command = display_data.get("Exec", "")
            available = self._try_exec_available(state_data.get("TryExec", ""))
            session_visible = self._matches_desktop(state_data)

            entries.append(StartupEntry(
                filename=filename,
                name=name,
                command=command,
                source_path=source_path,
                system_path=system_path,
                user_path=self.user_autostart / filename,
                is_user_entry=user_path is not None and system_path is None,
                has_system_entry=system_path is not None,
                enabled=not hidden and gnome_enabled,
                available=available,
                session_visible=session_visible,
                publisher=publisher,
            ))
        return entries

    def set_enabled(self, entry: StartupEntry, enabled: bool) -> None:
        """Write a user entry or override; never edit a system .desktop file."""
        if entry.has_system_entry and enabled:
            user_data = self._read_desktop_entry(entry.user_path)
            if user_data.get("X-TaskManager-Disabled-System-Entry", "").casefold() == "true":
                manager_keys = {
                    "Hidden",
                    "X-GNOME-Autostart-enabled",
                    "X-TaskManager-Disabled-System-Entry",
                }
                user_overrides = set(user_data) - manager_keys
                if not user_overrides:
                    entry.user_path.unlink()
                    return
            # XDG gives the user file precedence over the system file. If the
            # user entry has no command yet, copy the complete system entry so
            # enabling it does not leave an incomplete override.
            system_data = self._read_desktop_entry(entry.system_path)
            if not user_data.get("Exec") and system_data.get("Exec") and entry.system_path:
                self._materialize_system_override(entry.system_path, entry.user_path, user_data)
                return

        self._write_desktop_keys(entry.user_path, {
            "Hidden": "false" if enabled else "true",
            "X-GNOME-Autostart-enabled": "true" if enabled else "false",
            **({"X-TaskManager-Disabled-System-Entry": "true"}
               if entry.has_system_entry and not enabled and not entry.user_path.exists() else {}),
        })

    @staticmethod
    def _read_desktop_entry(path: Path | None) -> dict[str, str]:
        if path is None:
            return {}
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return {}

        values: dict[str, str] = {}
        in_desktop_entry = False
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                in_desktop_entry = stripped == "[Desktop Entry]"
                continue
            if in_desktop_entry and "=" in line and not stripped.startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
        return values

    @staticmethod
    def _localized_name(data: dict[str, str]) -> str:
        name = data.get("Name", "").strip()
        if name:
            return name
        for key, value in data.items():
            if key.startswith("Name[") and value.strip():
                return value.strip()
        return ""

    @staticmethod
    def _publisher(data: dict[str, str]) -> str:
        """Read an optional publisher/vendor label from desktop-entry metadata."""
        for key in ("X-Publisher", "X-AppStream-Publisher", "Vendor", "Publisher"):
            value = data.get(key, "").strip()
            if value:
                return value
        return ""

    @staticmethod
    def _try_exec_available(value: str) -> bool:
        executable = value.strip()
        if not executable:
            return True
        if os.path.isabs(executable):
            return os.path.isfile(executable) and os.access(executable, os.X_OK)
        if os.sep in executable:
            candidate = Path.cwd() / executable
            return candidate.is_file() and os.access(candidate, os.X_OK)
        return shutil.which(executable) is not None

    def _matches_desktop(self, data: dict[str, str]) -> bool:
        if not self.desktop_names:
            return True
        only_show_in = self._desktop_list(data.get("OnlyShowIn", ""))
        not_show_in = self._desktop_list(data.get("NotShowIn", ""))
        if only_show_in and not (only_show_in & self.desktop_names):
            return False
        if not_show_in & self.desktop_names:
            return False
        return True

    @staticmethod
    def _desktop_list(value: str) -> set[str]:
        return {item.strip().casefold() for item in value.split(";") if item.strip()}

    @staticmethod
    def _write_desktop_keys(path: Path, values: dict[str, str]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            lines = []

        if not any(line.strip() == "[Desktop Entry]" for line in lines):
            lines = ["[Desktop Entry]", *lines]

        output: list[str] = []
        written: set[str] = set()
        in_desktop_entry = False
        desktop_group_found = False

        def append_missing_keys() -> None:
            for key, value in values.items():
                if key not in written:
                    output.append(f"{key}={value}")
                    written.add(key)

        for line in lines:
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                if in_desktop_entry:
                    append_missing_keys()
                in_desktop_entry = stripped == "[Desktop Entry]"
                desktop_group_found = desktop_group_found or in_desktop_entry
                output.append(line)
                continue

            if in_desktop_entry and "=" in line and not stripped.startswith("#"):
                key = line.split("=", 1)[0].strip()
                if key in values:
                    if key not in written:
                        output.append(f"{key}={values[key]}")
                        written.add(key)
                    continue
            output.append(line)

        if in_desktop_entry:
            append_missing_keys()
        elif not desktop_group_found:
            output.append("[Desktop Entry]")
            append_missing_keys()

        temporary_path = path.with_name(path.name + ".tmp")
        temporary_path.write_text("\n".join(output) + "\n", encoding="utf-8")
        temporary_path.replace(path)

    def _materialize_system_override(self, system_path: Path, user_path: Path, user_data: dict[str, str]) -> None:
        """Copy a system entry to user config, retaining user-specific keys."""
        try:
            contents = system_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            contents = "[Desktop Entry]\n"
        overrides = {
            key: value for key, value in user_data.items()
            if key not in {"Hidden", "X-GNOME-Autostart-enabled", "X-TaskManager-Disabled-System-Entry"}
        }
        user_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = user_path.with_name(user_path.name + ".tmp")
        temporary_path.write_text(contents, encoding="utf-8")
        temporary_path.replace(user_path)
        self._write_desktop_keys(user_path, {
            **overrides,
            "Hidden": "false",
            "X-GNOME-Autostart-enabled": "true",
        })
