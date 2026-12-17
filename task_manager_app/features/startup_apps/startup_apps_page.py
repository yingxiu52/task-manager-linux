"""View and toggle applications launched with the desktop session."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QMenu,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...ui.theme import COLORS
from .startup_manager import StartupAppsManager, StartupEntry
from ...ui.widgets import PageActions


class StartupTableItem(QTableWidgetItem):
    SORT_ROLE = Qt.ItemDataRole.UserRole + 1

    def __init__(self, text: str, sort_value: int | str, filename: str) -> None:
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, filename)
        self.setData(self.SORT_ROLE, sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        left = self.data(self.SORT_ROLE)
        right = other.data(self.SORT_ROLE)
        try:
            return float(left) < float(right)
        except (TypeError, ValueError):
            return str(left).casefold() < str(right).casefold()


class StartupAppsPage(QWidget):
    COLUMNS = ["Application", "Publisher", "Status", "Startup Impact", "Source", "Command"]
    STATUS_ORDER = {
        "enabled": 0,
        "disabled": 1,
        "unavailable": 2,
        "not for this desktop": 3,
    }
    IMPACT_ORDER = {
        "high": 0,
        "medium": 1,
        "low": 2,
        "not measured": 3,
        "not active": 4,
        "disabled": 5,
    }
    SOURCE_ORDER = {"user": 0, "user override": 1, "system": 2}

    def __init__(self, manager: StartupAppsManager | None = None) -> None:
        super().__init__()
        self.manager = manager or StartupAppsManager()
        self.entries: dict[str, StartupEntry] = {}
        self._search_text = ""
        self._build_ui()
        self.refresh()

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
        title = QLabel("Startup Apps")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        bar.addWidget(title)
        bar.addStretch(1)
        self.page_actions = PageActions(
            "Search startup apps", parent=toolbar,
        )
        self.page_actions.search_changed.connect(self.set_search)
        self.page_actions.reload_requested.connect(self.refresh)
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
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setMinimumHeight(44)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeaderItem(1).setToolTip(
            "Publisher is read from optional vendor metadata in the desktop entry."
        )
        self.table.horizontalHeaderItem(3).setToolTip(
            "Linux desktop autostart entries do not provide a standardized startup-impact measurement."
        )
        self.table.viewport().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.table.viewport().installEventFilter(self)
        root.addWidget(self.table, 1)

        footer = QWidget()
        footer.setStyleSheet(
            f"background: {COLORS['surface']}; border-top: 1px solid {COLORS['border']};"
        )
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(18, 7, 18, 7)
        self.count_label = QLabel("Reading startup entries…")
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

    def refresh(self) -> None:
        try:
            entries = self.manager.scan()
        except OSError as error:
            QMessageBox.warning(self, "Startup apps", f"Could not read startup entries:\n{error}")
            return

        sorting = self.table.isSortingEnabled()
        sort_column = self.table.horizontalHeader().sortIndicatorSection()
        sort_order = self.table.horizontalHeader().sortIndicatorOrder()
        selected_item = self.table.item(self.table.currentRow(), 0)
        selected_filename = selected_item.data(Qt.ItemDataRole.UserRole) if selected_item else None
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self.entries = {entry.filename: entry for entry in entries}

        for entry in entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            status = self._status_text(entry)
            impact = self._impact_text(entry)
            source = self._source_text(entry)
            values = [
                entry.name,
                entry.publisher or "—",
                status,
                impact,
                source,
                entry.command or "—",
            ]
            for column, text in enumerate(values):
                sort_value = self._sort_value(
                    column, entry, status, impact, source,
                )
                item = StartupTableItem(text, sort_value, entry.filename)
                if column == 2:
                    item.setForeground(QColor(self._status_color(entry)))
                    if entry.enabled and not entry.available:
                        item.setToolTip("The TryExec program could not be found.")
                    elif entry.enabled and not entry.session_visible:
                        item.setToolTip("This entry is excluded for the current desktop session.")
                if column == 1 and not entry.publisher:
                    item.setToolTip("No publisher metadata is included in this desktop entry.")
                if column == 3 and impact == "Not measured":
                    item.setToolTip(
                        "Startup impact is not estimated because Linux does not provide a standard per-entry measurement."
                    )
                if column == 5:
                    item.setToolTip(entry.command or "No Exec command in this entry")
                self.table.setItem(row, column, item)

        self.table.setSortingEnabled(sorting)
        if sorting and sort_column >= 0:
            self.table.sortItems(sort_column, sort_order)
        self._apply_filter()
        if selected_filename:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if (
                    item
                    and item.data(Qt.ItemDataRole.UserRole) == selected_filename
                    and not self.table.isRowHidden(row)
                ):
                    self.table.selectRow(row)
                    break
    def eventFilter(self, watched, event) -> bool:
        if (
            watched is self.table.viewport()
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.RightButton
        ):
            self._show_startup_context_menu(event.position().toPoint())
            return True
        return super().eventFilter(watched, event)

    def _show_startup_context_menu(self, position) -> None:
        index = self.table.indexAt(position)
        if not index.isValid():
            return
        row = index.row()
        item = self.table.item(row, 0)
        if item is None:
            return
        self.table.setCurrentCell(row, 0)
        self.table.selectRow(row)
        filename = item.data(Qt.ItemDataRole.UserRole)
        entry = self.entries.get(filename)
        if entry is None:
            return

        menu = QMenu(self)
        enable = menu.addAction("Enable")
        disable = menu.addAction("Disable")
        enable.setEnabled(not entry.enabled)
        disable.setEnabled(entry.enabled)
        enable.triggered.connect(
            lambda checked=False, name=filename: self._set_entry_enabled(name, True)
        )
        disable.triggered.connect(
            lambda checked=False, name=filename: self._set_entry_enabled(name, False)
        )
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _set_entry_enabled(self, filename: str, enabled: bool) -> None:
        entry = self.entries.get(filename)
        if entry is None:
            return
        try:
            self.manager.set_enabled(entry, enabled)
        except OSError as error:
            QMessageBox.warning(
                self,
                "Startup apps",
                f"Could not update {entry.name}:\n{error}",
            )
            return
        self.refresh()

    def _apply_filter(self) -> None:
        visible = 0
        for row in range(self.table.rowCount()):
            parts = [
                self.table.item(row, column).text()
                for column in range(self.table.columnCount())
                if self.table.item(row, column)
            ]
            hidden = bool(
                self._search_text
                and self._search_text not in " ".join(parts).casefold()
            )
            self.table.setRowHidden(row, hidden)
            visible += not hidden

        total = len(self.entries)
        if self._search_text:
            self.count_label.setText(f"{visible} matching startup entries · {total} total")
        elif total:
            enabled = sum(entry.enabled for entry in self.entries.values())
            self.count_label.setText(f"{total} startup entries · {enabled} enabled")
        else:
            self.count_label.setText("No startup entries found")

    @staticmethod
    def _status_text(entry: StartupEntry) -> str:
        if not entry.enabled:
            return "Disabled"
        if not entry.available:
            return "Unavailable"
        if not entry.session_visible:
            return "Not for this desktop"
        return "Enabled"

    @staticmethod
    def _impact_text(entry: StartupEntry) -> str:
        if not entry.enabled:
            return "Disabled"
        if not entry.available or not entry.session_visible:
            return "Not active"
        return "Not measured"

    def _status_color(self, entry: StartupEntry) -> str:
        if not entry.enabled:
            return COLORS["muted"]
        if not entry.available or not entry.session_visible:
            return COLORS["amber"]
        return COLORS["mint"]

    @classmethod
    def _sort_value(
        cls,
        column: int,
        entry: StartupEntry,
        status: str,
        impact: str,
        source: str,
    ) -> int | str:
        if column == 0:
            return entry.name.casefold()
        if column == 1:
            return entry.publisher.casefold()
        if column == 2:
            return cls.STATUS_ORDER.get(status.casefold(), 99)
        if column == 3:
            return cls.IMPACT_ORDER.get(impact.casefold(), 99)
        if column == 4:
            return cls.SOURCE_ORDER.get(source.casefold(), 99)
        return entry.command.casefold()

    @staticmethod
    def _source_text(entry: StartupEntry) -> str:
        if entry.is_user_entry:
            return "User"
        if entry.user_path.exists():
            return "User override"
        return "System"
