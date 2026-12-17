"""Dialog for selecting a Linux nice value."""

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)

from ...ui.theme import COLORS
from ...core.monitor import ProcessRecord


class ProcessPriorityDialog(QDialog):
    def __init__(self, process: ProcessRecord, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Set priority — {process.name}")
        self.setMinimumWidth(430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        description = QLabel(
            f"Set the CPU scheduling priority for {process.name} (PID {process.pid})."
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        form = QFormLayout()
        form.setHorizontalSpacing(18)
        self.nice_spin = QSpinBox()
        self.nice_spin.setRange(-20, 19)
        self.nice_spin.setValue(process.nice if process.nice is not None else 0)
        form.addRow("Linux nice value", self.nice_spin)
        layout.addLayout(form)

        help_text = QLabel(
            "-20 is the highest priority and 19 is the lowest. A lower number may require "
            "system authentication. Linux applies nice values per thread, so this PID's "
            "thread may be affected rather than every thread in a multi-threaded app."
        )
        help_text.setWordWrap(True)
        help_text.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        layout.addWidget(help_text)

        buttons = QDialogButtonBox()
        apply_button = buttons.addButton("Apply", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        apply_button.setDefault(True)
        apply_button.setStyleSheet(f"color: {COLORS['mint']};")
        apply_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def nice_value(self) -> int:
        return self.nice_spin.value()
