"""Systemd service list with permission-mediated actions."""

from PySide6.QtCore import QEvent, QPoint, QProcess, Qt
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
from .service_manager import ServiceManagerError, ServiceRecord, SystemdServiceManager
from ...ui.widgets import PageActions


class ServiceItem(QTableWidgetItem):
    def __init__(self, text: str, sort_value: str) -> None:
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        return str(self.data(Qt.ItemDataRole.UserRole)).casefold() < str(
            other.data(Qt.ItemDataRole.UserRole)
        ).casefold()


class ServicesPage(QWidget):
    COLUMNS = ["Service", "Status", "Startup", "Description"]

    def __init__(self, manager: SystemdServiceManager | None = None) -> None:
        super().__init__()
        self.manager = manager or SystemdServiceManager()
        self._search_text = ""
        self._services: dict[str, ServiceRecord] = {}
        self._action_process: QProcess | None = None
        self._pending_action = ""
        self._pending_service: ServiceRecord | None = None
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
        title = QLabel("Services")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        bar.addWidget(title)
        bar.addStretch(1)
        self.page_actions = PageActions(
            "Search services or descriptions", parent=toolbar,
        )
        self.page_actions.search_changed.connect(self.set_search)
        self.page_actions.reload_requested.connect(self.refresh)
        self.refresh_action = self.page_actions.reload_action
        bar.addWidget(self.page_actions)
        root.addWidget(toolbar)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.viewport().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.table.viewport().installEventFilter(self)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(35)
        self.table.horizontalHeader().setMinimumHeight(44)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        footer = QWidget()
        footer.setStyleSheet(
            f"background: {COLORS['surface']}; border-top: 1px solid {COLORS['border']};"
        )
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(18, 7, 18, 7)
        self.count_label = QLabel("Service list has not been loaded")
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

    def select_service(self, service_name: str) -> bool:
        """Filter to and select a service referenced by a process cgroup."""
        self.page_actions.focus_search()
        self.page_actions.search_edit.setText(service_name)
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole + 1) == service_name:
                if self.table.isRowHidden(row):
                    return False
                self.table.setCurrentItem(item)
                self.table.selectRow(row)
                self.table.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)
                return True
        return False

    def refresh(self) -> None:
        selected_name = self._selected_service_name()
        try:
            services = self.manager.scan()
        except ServiceManagerError as error:
            self._services = {}
            self.table.setRowCount(0)
            self.count_label.setText(f"Could not load systemd services: {error}")
            return

        sorting = self.table.isSortingEnabled()
        sort_column = self.table.horizontalHeader().sortIndicatorSection()
        sort_order = self.table.horizontalHeader().sortIndicatorOrder()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self._services = {service.name: service for service in services}

        for service in services:
            row = self.table.rowCount()
            self.table.insertRow(row)
            status, color = self._status_text(service)
            startup = service.file_state.replace("-", " ").title()
            values = [service.name, status, startup, service.description]
            for column, text in enumerate(values):
                item = ServiceItem(text, text.casefold())
                item.setData(Qt.ItemDataRole.UserRole + 1, service.name)
                if column == 1:
                    item.setForeground(QColor(color))
                if column == 0:
                    item.setToolTip(
                        f"{service.name}\nActive: {service.active_state} ({service.sub_state})\n"
                        f"Startup: {service.file_state}\nPreset: {service.preset or 'unknown'}"
                    )
                self.table.setItem(row, column, item)

        self.table.setSortingEnabled(sorting)
        if sorting and sort_column >= 0:
            self.table.sortItems(sort_column, sort_order)
        self._update_summary()
        self._apply_filter()
        self._restore_selection(selected_name)

    def _selected_service_name(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole + 1)

    def _restore_selection(self, service_name: str | None) -> None:
        if service_name is None:
            return
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole + 1) == service_name:
                if not self.table.isRowHidden(row):
                    self.table.selectRow(row)
                break

    def eventFilter(self, watched, event) -> bool:
        if (
            watched is self.table.viewport()
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.RightButton
        ):
            self._show_service_context_menu(event.position().toPoint())
            return True
        return super().eventFilter(watched, event)

    def _show_service_context_menu(self, position: QPoint) -> None:
        index = self.table.indexAt(position)
        if not index.isValid():
            return
        row = index.row()
        item = self.table.item(row, 0)
        if item is None:
            return
        self.table.setCurrentCell(row, 0)
        self.table.selectRow(row)

        service_name = item.data(Qt.ItemDataRole.UserRole + 1)
        service = self._services.get(service_name) if service_name else None
        if service is None:
            return
        visible = not self.table.isRowHidden(row)
        active = service.active_state == "active"
        transition = service.active_state in {"activating", "deactivating"}
        template = service.is_template
        masked = service.file_state in {"masked", "masked-runtime"}
        action_pending = self._action_process is not None
        can_authorize = bool(self.manager.pkexec_path and self.manager.systemctl_path)

        menu = QMenu(self)
        start = menu.addAction("Start")
        stop = menu.addAction("Stop")
        restart = menu.addAction("Restart")
        start.setEnabled(
            visible and not active and not transition and not masked
            and not template and not action_pending and can_authorize
        )
        stop.setEnabled(
            visible and active and not template and not action_pending and can_authorize
        )
        restart.setEnabled(
            visible and active and not template and not action_pending and can_authorize
        )
        if not can_authorize:
            for action in (start, stop, restart):
                action.setToolTip("pkexec is unavailable; service actions are disabled")
        start.triggered.connect(
            lambda checked=False, name=service_name: self._request_action("start", name)
        )
        stop.triggered.connect(
            lambda checked=False, name=service_name: self._request_action("stop", name)
        )
        restart.triggered.connect(
            lambda checked=False, name=service_name: self._request_action("restart", name)
        )
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _update_reload_action(self) -> None:
        if self.refresh_action is not None:
            self.refresh_action.setEnabled(self._action_process is None)

    def _request_action(self, action: str, service_name: str | None = None) -> None:
        service_name = service_name or self._selected_service_name()
        service = self._services.get(service_name) if service_name else None
        if service is None:
            return
        answer = QMessageBox.question(
            self,
            f"{action.title()} service",
            f"{action.title()} {service.name}?\n\n"
            "This changes the system service state and may affect other applications.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            command = self.manager.action_command(action, service)
        except (ServiceManagerError, ValueError) as error:
            QMessageBox.warning(self, "Service action unavailable", str(error))
            return

        self._pending_action = action
        self._pending_service = service
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.finished.connect(self._on_action_finished)
        process.errorOccurred.connect(self._on_process_error)
        self._action_process = process
        self._update_reload_action()
        process.start(command[0], command[1:])

    def _on_action_finished(self, exit_code: int, _exit_status: QProcess.ExitStatus) -> None:
        process = self._action_process
        if process is None:
            return
        output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
        service = self._pending_service
        action = self._pending_action
        self._action_process = None
        self._pending_service = None
        self._pending_action = ""
        self._update_reload_action()

        if exit_code == 0:
            self.refresh()
            return

        detail = output or f"The authorization or systemctl command exited with code {exit_code}."
        QMessageBox.warning(
            self,
            "Service action failed",
            f"Could not {action} {service.name if service else 'the service'}.\n\n{detail}",
        )
        self.refresh()

    def _on_process_error(self, error: QProcess.ProcessError) -> None:
        if error != QProcess.ProcessError.FailedToStart or self._action_process is None:
            return
        message = self._action_process.errorString()
        service = self._pending_service
        action = self._pending_action
        self._action_process = None
        self._pending_service = None
        self._pending_action = ""
        self._update_reload_action()
        QMessageBox.warning(
            self,
            "Service action failed",
            f"Could not start the authorization prompt for {action} "
            f"{service.name if service else 'the service'}:\n\n{message}",
        )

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
        if self._search_text:
            self.count_label.setText(f"{visible} matching services · {len(self._services)} total")
        else:
            self._update_summary()

    def _update_summary(self) -> None:
        active = sum(service.active_state == "active" for service in self._services.values())
        failed = sum(service.active_state == "failed" for service in self._services.values())
        self.count_label.setText(
            f"{len(self._services)} system services · {active} active · {failed} failed"
        )

    @staticmethod
    def _status_text(service: ServiceRecord) -> tuple[str, str]:
        active = service.active_state.casefold()
        sub = service.sub_state.casefold()
        if active == "active":
            if sub == "running":
                return "Running", COLORS["mint"]
            return "Active", COLORS["mint"]
        if active == "activating":
            return "Starting", COLORS["cyan"]
        if active == "deactivating":
            return "Stopping", COLORS["amber"]
        if active == "failed":
            return "Failed", COLORS["red"]
        return "Stopped", COLORS["muted"]
