"""App History page for cumulative CPU and disk activity."""

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...ui.theme import COLORS, format_bytes
from .history import AppHistoryStore, format_duration
from ...ui.widgets import PageActions


class HistoryItem(QTableWidgetItem):
    def __init__(self, text: str, sort_value: float | str) -> None:
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        left = self.data(Qt.ItemDataRole.UserRole)
        right = other.data(Qt.ItemDataRole.UserRole)
        try:
            return float(left) < float(right)
        except (TypeError, ValueError):
            return str(left).casefold() < str(right).casefold()


class AppHistoryPage(QWidget):
    refresh_requested = Signal()
    COLUMNS = ["App / Process", "CPU Time", "Disk Read", "Disk Write", "Last Seen"]
    APP_KEY_ROLE = Qt.ItemDataRole.UserRole + 1

    def __init__(self, store: AppHistoryStore) -> None:
        super().__init__()
        self.store = store
        self._search_text = ""
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        toolbar = QWidget()
        toolbar.setStyleSheet(
            f"background: {COLORS['surface']}; border-bottom: 1px solid {COLORS['border']};"
        )
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(18, 8, 18, 8)
        title = QLabel("App History")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        bar.addWidget(title)
        bar.addStretch(1)
        clear_button = QPushButton("Clear Usage History")
        clear_button.setToolTip(
            "Reset saved totals. Usage is accumulated while Task Manager monitors processes."
        )
        clear_button.clicked.connect(self._confirm_clear)
        bar.addWidget(clear_button)
        self.page_actions = PageActions(
            "Search app or process name", parent=toolbar,
        )
        self.page_actions.search_changed.connect(self.set_search)
        self.page_actions.reload_requested.connect(self.refresh_requested.emit)
        bar.addWidget(self.page_actions)
        root.addWidget(toolbar)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.horizontalHeader().setMinimumHeight(44)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, len(self.COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.table, 1)

        footer = QWidget()
        footer.setStyleSheet(
            f"background: {COLORS['surface']}; border-top: 1px solid {COLORS['border']};"
        )
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(18, 7, 18, 7)
        self.count_label = QLabel("No usage history yet")
        self.count_label.setStyleSheet(f"color: {COLORS['muted']};")
        footer_layout.addWidget(self.count_label)
        footer_layout.addStretch(1)
        root.addWidget(footer)

    def set_search(self, text: str) -> None:
        self._search_text = text.strip().casefold()
        self._apply_filter()

    def focus_search(self) -> None:
        self.page_actions.focus_search()

    def clear_search(self, hide: bool = False) -> None:
        self.page_actions.clear_search(hide=hide)

    def update_data(self) -> None:
        sorting = self.table.isSortingEnabled()
        sort_column = self.table.horizontalHeader().sortIndicatorSection()
        sort_order = self.table.horizontalHeader().sortIndicatorOrder()
        selected_item = self.table.item(self.table.currentRow(), 0)
        selected_key = selected_item.data(self.APP_KEY_ROLE) if selected_item else None
        scroll_value = self.table.verticalScrollBar().value()
        self.table.setSortingEnabled(False)

        existing_rows = {}
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                key = item.data(self.APP_KEY_ROLE)
                if key is not None:
                    existing_rows[str(key)] = row

        apps = sorted(self.store.apps.items(), key=lambda pair: pair[1].name.casefold())
        for app_key, app in apps:
            values: list[tuple[str, float | str]] = [
                (app.name, app.name.casefold()),
                (format_duration(app.cpu_time_seconds), app.cpu_time_seconds),
                (format_bytes(app.disk_read_bytes), app.disk_read_bytes),
                (format_bytes(app.disk_write_bytes), app.disk_write_bytes),
                (
                    datetime.fromtimestamp(app.last_seen).strftime("%Y-%m-%d %H:%M")
                    if app.last_seen else "—",
                    app.last_seen,
                ),
            ]
            row = existing_rows.pop(app_key, None)
            if row is None:
                row = self.table.rowCount()
                self.table.insertRow(row)
            for column, (text, sort_value) in enumerate(values):
                item = self.table.item(row, column)
                if item is None:
                    item = HistoryItem(text, sort_value)
                    self.table.setItem(row, column, item)
                else:
                    item.setText(text)
                    item.setData(Qt.ItemDataRole.UserRole, sort_value)
                item.setData(self.APP_KEY_ROLE, app_key)
                if column:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )

        for row in sorted(existing_rows.values(), reverse=True):
            self.table.removeRow(row)

        self.table.setSortingEnabled(sorting)
        if sorting and sort_column >= 0:
            self.table.sortItems(sort_column, sort_order)
        if selected_key is not None:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item and item.data(self.APP_KEY_ROLE) == selected_key:
                    self.table.selectRow(row)
                    self.table.scrollToItem(item, QAbstractItemView.ScrollHint.EnsureVisible)
                    break
        else:
            self.table.verticalScrollBar().setValue(scroll_value)
        self.count_label.setText(
            f"{len(self.store.apps)} app/process groups"
            if self.store.apps else "No usage history yet"
        )
        self._apply_filter()

    def flush(self) -> None:
        self.store.save()

    def _confirm_clear(self) -> None:
        answer = QMessageBox.question(
            self,
            "Clear usage history",
            "Delete the saved app usage history? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.clear()
            self.update_data()

    def _apply_filter(self) -> None:
        visible = 0
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            hidden = bool(
                self._search_text
                and item
                and self._search_text not in item.text().casefold()
            )
            self.table.setRowHidden(row, hidden)
            if not hidden:
                visible += 1
        if self._search_text:
            self.count_label.setText(f"{visible} matching app/process groups")
        else:
            total = len(self.store.apps)
            self.count_label.setText(
                f"{total} app/process groups" if total else "No usage history yet"
            )
