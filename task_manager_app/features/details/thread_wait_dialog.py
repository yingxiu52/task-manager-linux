"""Dialog showing Linux thread states and kernel wait channels."""

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ...ui.theme import COLORS
from ...core.monitor import ProcessRecord
from .process_inspection import read_thread_wait_records


class ThreadWaitDialog(QDialog):
    def __init__(self, record: ProcessRecord, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Thread wait states — {record.name} (PID {record.pid})")
        self.resize(760, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        note = QLabel(
            "Linux exposes each thread's scheduler state and kernel wait channel. "
            "This is useful diagnostic information, but it is not a full dependency chain like Windows Wait Chain."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {COLORS['muted']};")
        layout.addWidget(note)

        records = read_thread_wait_records(record)
        self.table = QTableWidget(len(records), 4)
        self.table.setHorizontalHeaderLabels(["TID", "Thread", "State", "Kernel wait channel"])
        self.table.setSortingEnabled(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for row, thread in enumerate(records):
            for column, value in enumerate((
                str(thread.thread_id), thread.name, thread.state, thread.wait_channel,
            )):
                self.table.setItem(row, column, QTableWidgetItem(value))
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)
