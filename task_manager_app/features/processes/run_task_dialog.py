"""Dialog for launching an executable from the Processes page."""

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from ...ui.theme import COLORS
from .task_launcher import TaskLaunchError, launch_task


class RunTaskDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Run new task")
        self.setMinimumWidth(470)
        self.process_id: int | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        prompt = QLabel("Enter an application or executable to launch:")
        layout.addWidget(prompt)

        self.command_edit = QLineEdit()
        self.command_edit.setPlaceholderText("For example: firefox or code .")
        self.command_edit.setStyleSheet(
            f"QLineEdit {{ color: {COLORS['text']}; background: {COLORS['surface_input']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 7px; padding: 9px; }} "
            f"QLineEdit:focus {{ border-color: {COLORS['cyan']}; }}"
        )
        self.command_edit.returnPressed.connect(self._launch)
        layout.addWidget(self.command_edit)

        help_text = QLabel(
            "Arguments in quotes are supported. Shell operators such as | and && are not interpreted."
        )
        help_text.setWordWrap(True)
        help_text.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        layout.addWidget(help_text)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {COLORS['red']};")
        layout.addWidget(self.error_label)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        run_button = buttons.addButton("Run", QDialogButtonBox.ButtonRole.AcceptRole)
        run_button.setDefault(True)
        run_button.setStyleSheet(f"color: {COLORS['mint']};")
        run_button.clicked.connect(lambda checked=False: self._launch())
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _launch(self) -> None:
        try:
            self.process_id = launch_task(self.command_edit.text())
        except TaskLaunchError as error:
            self.error_label.setText(str(error))
            return
        self.accept()
