"""Read-only properties dialog for a selected process."""

from datetime import datetime

import psutil
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)

from ...ui.theme import COLORS, format_bytes
from ...core.monitor import ProcessRecord


class ProcessPropertiesDialog(QDialog):
    def __init__(self, record: ProcessRecord, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Properties — {record.name}")
        self.setMinimumWidth(560)
        self.setMaximumWidth(760)
        self._build_ui(record)

    def _build_ui(self, record: ProcessRecord) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        title = QLabel(record.name)
        title.setStyleSheet(f"font-size: 13pt; font-weight: 700; color: {COLORS['cyan']};")
        layout.addWidget(title)

        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        process = None
        identity_ok = False
        try:
            process = psutil.Process(record.pid)
            identity_ok = (
                record.started_at > 0
                and abs(process.create_time() - record.started_at) <= 0.01
            )
        except (psutil.Error, OSError):
            pass

        if identity_ok and process is not None:
            executable = self._read(process.exe)
            working_directory = self._read(process.cwd)
            parent_pid = self._read(process.ppid)
            cpu_times = self._read(process.cpu_times)
            cpu_time = (
                f"{cpu_times.user + cpu_times.system:.2f} seconds"
                if hasattr(cpu_times, "user") and hasattr(cpu_times, "system")
                else cpu_times
            )
        else:
            unavailable = "Process ended or PID was reused"
            executable = working_directory = parent_pid = cpu_time = unavailable

        started = (
            datetime.fromtimestamp(record.started_at).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
            if record.started_at > 0
            else "Unavailable"
        )
        disk_io = (
            f"{format_bytes(record.disk_read_bytes)} / {format_bytes(record.disk_write_bytes)}"
            if record.disk_read_bytes is not None and record.disk_write_bytes is not None
            else "Unavailable"
        )
        rows = (
            ("PID", str(record.pid)),
            ("Status", record.status.replace("-", " ").title()),
            ("User", record.username),
            ("Parent PID", str(parent_pid)),
            ("Executable", str(executable)),
            ("Working directory", str(working_directory)),
            ("Command line", record.command or "Unavailable"),
            ("Started", started),
            ("CPU usage", f"{record.cpu_percent:.1f}%"),
            ("CPU time", str(cpu_time)),
            ("Memory", format_bytes(record.memory_bytes)),
            ("CPU priority (nice)", str(record.nice) if record.nice is not None else "Unavailable"),
            ("Disk read / written", disk_io),
        )

        for label_text, value_text in rows:
            label = QLabel(label_text)
            label.setStyleSheet(f"color: {COLORS['muted']};")
            value = QLabel(value_text)
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setStyleSheet(f"color: {COLORS['text']};")
            form.addRow(label, value)

        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

    @staticmethod
    def _read(callable_value):
        try:
            return callable_value()
        except psutil.AccessDenied:
            return "Access denied"
        except psutil.NoSuchProcess:
            return "Process ended"
        except (psutil.Error, OSError):
            return "Unavailable"
