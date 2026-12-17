"""Inspect systemd services and prepare authorized service actions."""

from dataclasses import dataclass
import os
import shutil
import subprocess


class ServiceManagerError(Exception):
    """Raised when the systemd service list cannot be read or controlled."""


@dataclass(slots=True)
class ServiceRecord:
    name: str
    active_state: str
    sub_state: str
    file_state: str
    preset: str
    description: str

    @property
    def is_template(self) -> bool:
        return self.name.endswith("@.service")


class SystemdServiceManager:
    def __init__(self) -> None:
        self.systemctl_path = shutil.which("systemctl")
        self.pkexec_path = shutil.which("pkexec")

    def scan(self) -> list[ServiceRecord]:
        if not self.systemctl_path:
            raise ServiceManagerError("systemctl is not installed on this system.")

        env = os.environ.copy()
        env.update({
            "LC_ALL": "C",
            "SYSTEMD_COLORS": "0",
            "SYSTEMD_PAGER": "cat",
        })
        unit_files = self._run_systemctl(
            ["list-unit-files", "--type=service", "--no-legend", "--no-pager"], env
        )
        runtime_units = self._run_systemctl(
            ["list-units", "--type=service", "--all", "--no-legend", "--no-pager", "--plain", "--full"],
            env,
        )

        installed: dict[str, tuple[str, str]] = {}
        for line in unit_files.splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[0].endswith(".service"):
                installed[fields[0]] = (fields[1], fields[2] if len(fields) > 2 else "")

        runtime: dict[str, tuple[str, str, str]] = {}
        for line in runtime_units.splitlines():
            row = line.strip()
            if row.startswith(("●", "○")):
                row = row[1:].lstrip()
            fields = row.split(None, 4)
            if len(fields) < 4 or not fields[0].endswith(".service"):
                continue
            name, _load_state, active_state, sub_state = fields[:4]
            description = fields[4] if len(fields) > 4 else ""
            runtime[name] = (active_state, sub_state, description)

        services: list[ServiceRecord] = []
        for name in sorted(installed.keys() | runtime.keys(), key=str.casefold):
            file_state, preset = installed.get(name, ("not installed", ""))
            active_state, sub_state, description = runtime.get(
                name, ("inactive", "dead", "")
            )
            services.append(ServiceRecord(
                name=name,
                active_state=active_state,
                sub_state=sub_state,
                file_state=file_state,
                preset=preset,
                description=description or name.removesuffix(".service"),
            ))
        return services

    def action_command(self, action: str, service: ServiceRecord) -> list[str]:
        if action not in {"start", "stop", "restart"}:
            raise ValueError("Unsupported service action.")
        if not service.name.endswith(".service") or service.name.startswith("-"):
            raise ValueError("Invalid systemd service name.")
        if not self.systemctl_path:
            raise ServiceManagerError("systemctl is not installed on this system.")
        if not self.pkexec_path:
            raise ServiceManagerError(
                "pkexec is not available, so this app cannot request service-management permission."
            )
        return [self.pkexec_path, self.systemctl_path, action, service.name]

    def _run_systemctl(self, arguments: list[str], env: dict[str, str]) -> str:
        try:
            result = subprocess.run(
                [self.systemctl_path, *arguments],
                capture_output=True,
                text=True,
                timeout=15,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise ServiceManagerError("systemctl did not respond within 15 seconds.") from error
        except OSError as error:
            raise ServiceManagerError(str(error)) from error

        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise ServiceManagerError(detail or "systemctl could not read service information.")
        return result.stdout
