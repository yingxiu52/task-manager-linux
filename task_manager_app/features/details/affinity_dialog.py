"""Dialog for choosing the CPUs available to a process."""

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QVBoxLayout,
)

from ...ui.theme import COLORS


class ProcessAffinityDialog(QDialog):
    def __init__(
        self,
        process_name: str,
        pid: int,
        available_cpus: tuple[int, ...],
        current_affinity: tuple[int, ...],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Set affinity — {process_name}")
        self.setMinimumWidth(380)
        self._cpu_checks: dict[int, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        description = QLabel(
            f"Choose which CPUs {process_name} (PID {pid}) may run on."
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(10)
        selected = set(current_affinity)
        for index, cpu in enumerate(available_cpus):
            checkbox = QCheckBox(f"CPU {cpu}")
            checkbox.setChecked(cpu in selected)
            checkbox.toggled.connect(self._update_apply_button)
            grid.addWidget(checkbox, index // 4, index % 4)
            self._cpu_checks[cpu] = checkbox
        layout.addLayout(grid)

        note = QLabel(
            "At least one CPU must remain selected. Linux CPU affinity is per thread, "
            "so this PID's thread may be affected rather than every thread in a multi-threaded app. "
            "Changing system or other-user processes may ask for authentication."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        layout.addWidget(note)

        self.buttons = QDialogButtonBox()
        self.apply_button = self.buttons.addButton(
            "Apply", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.apply_button.setDefault(True)
        self.apply_button.setStyleSheet(f"color: {COLORS['mint']};")
        self.apply_button.clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._update_apply_button()

    @property
    def selected_cpus(self) -> tuple[int, ...]:
        return tuple(
            cpu for cpu, checkbox in self._cpu_checks.items() if checkbox.isChecked()
        )

    def _update_apply_button(self, _checked: bool = False) -> None:
        self.apply_button.setEnabled(bool(self.selected_cpus))
