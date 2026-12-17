"""Detailed process list and guarded end-process action."""

from datetime import datetime
import os
from pathlib import Path

import psutil
from PySide6.QtCore import QEvent, QProcess, QPoint, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...ui.theme import COLORS, format_bytes, format_rate
from .core_dump_manager import CoreDumpError, prepare_core_dump
from .affinity_dialog import ProcessAffinityDialog
from .affinity_manager import ProcessAffinityIdentityChanged, ProcessAffinityManager
from ...core.monitor import ProcessRecord
from ..processes.process_control import ProcessIdentityChanged, terminate_process
from .priority_dialog import ProcessPriorityDialog
from .priority_manager import ProcessPriorityIdentityChanged, ProcessPriorityManager
from .process_inspection import ProcessInspectionError, systemd_service_for_process
from .thread_wait_dialog import ThreadWaitDialog
from ...ui.widgets import PageActions


class DetailItem(QTableWidgetItem):
    def __init__(self, text: str, process_id: int, sort_value: float | int | str) -> None:
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, process_id)
        self.setData(Qt.ItemDataRole.UserRole + 1, sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        left = self.data(Qt.ItemDataRole.UserRole + 1)
        right = other.data(Qt.ItemDataRole.UserRole + 1)
        try:
            return float(left) < float(right)
        except (TypeError, ValueError):
            return str(left).casefold() < str(right).casefold()


class DetailsPage(QWidget):
    refresh_requested = Signal()
    go_to_service_requested = Signal(str)
    COLUMNS = [
        "Name", "PID", "Status", "User Name", "CPU", "Memory", "Disk", "Nice",
        "Started", "Command Line",
    ]

    def __init__(self) -> None:
        super().__init__()
        self._search_text = ""
        self._processes: dict[int, ProcessRecord] = {}
        self.confirm_before_end = True
        self.affinity_manager = ProcessAffinityManager()
        self._pending_affinity_change: tuple[
            int, float, tuple[int, ...], tuple[int, ...], QProcess
        ] | None = None
        self.priority_manager = ProcessPriorityManager()
        self._pending_priority_change: tuple[int, float, int, int, QProcess] | None = None
        self._core_dump_process: QProcess | None = None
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
        title = QLabel("Details")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        bar.addWidget(title)
        bar.addStretch(1)
        self.columns_button = QPushButton("Columns")
        self.columns_button.setToolTip("Choose which process details columns are visible")
        self.columns_button.clicked.connect(self._show_column_menu)
        bar.addWidget(self.columns_button)
        self.page_actions = PageActions(
            "Search process name, PID, user, or command", parent=toolbar,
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
        self.table.viewport().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.table.viewport().installEventFilter(self)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(33)
        self.table.horizontalHeader().setMinimumHeight(44)
        header = self.table.horizontalHeader()
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_column_menu_at)
        for column in range(len(self.COLUMNS) - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(len(self.COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        footer = QWidget()
        footer.setStyleSheet(
            f"background: {COLORS['surface']}; border-top: 1px solid {COLORS['border']};"
        )
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(18, 7, 18, 7)
        self.count_label = QLabel("Loading process details…")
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

    def _show_column_menu(self, _checked: bool = False) -> None:
        position = self.columns_button.mapToGlobal(
            self.columns_button.rect().bottomLeft()
        )
        self._exec_column_menu(position)

    def _show_column_menu_at(self, position) -> None:
        header = self.table.horizontalHeader()
        self._exec_column_menu(header.viewport().mapToGlobal(position))

    def _exec_column_menu(self, position) -> None:
        menu = QMenu(self)
        for column, name in enumerate(self.COLUMNS):
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(column))
            if column == 0:
                action.setEnabled(False)
                action.setToolTip("The process name column must remain visible")
            action.triggered.connect(
                lambda visible=False, selected=column:
                self.table.setColumnHidden(selected, not visible)
            )
        menu.exec(position)

    def select_process(self, process_id: int) -> bool:
        self._search_text = ""
        self._apply_filter()
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == process_id:
                self.table.setCurrentItem(item)
                self.table.selectRow(row)
                self.table.scrollToItem(
                    item, QAbstractItemView.ScrollHint.PositionAtCenter
                )
                return True
        return False

    def set_confirm_before_end(self, enabled: bool) -> None:
        self.confirm_before_end = bool(enabled)

    def update_data(self, processes: list[ProcessRecord]) -> None:
        selected_pid = self._selected_pid()
        self._processes = {process.pid: process for process in processes}
        sorting = self.table.isSortingEnabled()
        sort_column = self.table.horizontalHeader().sortIndicatorSection()
        sort_order = self.table.horizontalHeader().sortIndicatorOrder()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        for process in processes:
            row = self.table.rowCount()
            self.table.insertRow(row)
            started = (
                datetime.fromtimestamp(process.started_at).strftime("%Y-%m-%d %H:%M:%S")
                if process.started_at > 0 else "—"
            )
            disk_text = format_rate(process.disk_rate) if process.disk_rate is not None else "—"
            nice_text = str(process.nice) if process.nice is not None else "—"
            values: list[tuple[str, float | int | str]] = [
                (process.name, process.name.casefold()),
                (str(process.pid), process.pid),
                (process.status.replace("-", " ").title(), process.status.casefold()),
                (process.username, process.username.casefold()),
                (f"{process.cpu_percent:.1f}%", process.cpu_percent),
                (format_bytes(process.memory_bytes), process.memory_bytes),
                (disk_text, process.disk_rate if process.disk_rate is not None else -1),
                (nice_text, process.nice if process.nice is not None else -999),
                (started, process.started_at),
                (process.command or "—", (process.command or "").casefold()),
            ]
            for column, (text, sort_value) in enumerate(values):
                item = DetailItem(text, process.pid, sort_value)
                if column in {1, 4, 5, 6, 7}:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if column == 2:
                    item.setForeground(QColor(self._status_color(process.status)))
                if column == 9:
                    item.setToolTip(process.command or "No command line was reported")
                if column == 0:
                    item.setToolTip(
                        f"{process.name}\nPID: {process.pid}\nUser: {process.username}"
                    )
                self.table.setItem(row, column, item)

        self.table.setSortingEnabled(sorting)
        if sorting and sort_column >= 0:
            self.table.sortItems(sort_column, sort_order)
        self._apply_filter()
        self._restore_selection(selected_pid)
        self.count_label.setText(f"{len(processes)} processes")
        if self._search_text:
            visible = sum(
                not self.table.isRowHidden(row)
                for row in range(self.table.rowCount())
            )
            self.count_label.setText(f"{visible} matching processes")

    def _selected_pid(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        pid = item.data(Qt.ItemDataRole.UserRole) if item else None
        return int(pid) if pid is not None else None

    def _restore_selection(self, process_id: int | None) -> None:
        if process_id is None:
            return
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == process_id:
                if not self.table.isRowHidden(row):
                    self.table.setCurrentItem(item)
                    self.table.selectRow(row)
                break

    def eventFilter(self, watched, event) -> bool:
        if (
            watched is self.table.viewport()
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.RightButton
        ):
            self._show_process_context_menu(event.position().toPoint())
            return True
        return super().eventFilter(watched, event)

    def _show_process_context_menu(self, position: QPoint) -> None:
        index = self.table.indexAt(position)
        if not index.isValid():
            return
        row = index.row()
        item = self.table.item(row, 0)
        if item is None:
            return
        self.table.setCurrentCell(row, 0)
        self.table.selectRow(row)

        process_id = self._selected_pid()
        process = self._processes.get(process_id) if process_id is not None else None
        if process is None:
            return
        row_is_visible = not self.table.isRowHidden(row)
        actions_busy = (
            self._pending_priority_change is not None
            or self._pending_affinity_change is not None
        )
        can_manage = (
            process.pid != os.getpid()
            and process.started_at > 0
            and row_is_visible
        )

        menu = QMenu(self)
        set_priority = menu.addAction("Set priority")
        set_affinity = menu.addAction("Set affinity")
        end_process = menu.addAction("End process")
        menu.addSeparator()
        wait_states = menu.addAction("Thread wait states")
        create_dump = menu.addAction("Create core dump…")
        go_to_service = menu.addAction("Go to service")
        set_priority.setEnabled(can_manage and process.nice is not None and not actions_busy)
        set_affinity.setEnabled(can_manage and not actions_busy)
        end_process.setEnabled(can_manage)
        safe_process = bool(process and process.started_at > 0)
        wait_states.setEnabled(safe_process)
        create_dump.setEnabled(
            safe_process and process.pid != os.getpid() and self._core_dump_process is None
        )
        service_name = None
        if process and safe_process:
            try:
                service_name = systemd_service_for_process(process)
            except ProcessInspectionError:
                service_name = None
        go_to_service.setEnabled(bool(service_name))
        set_priority.triggered.connect(
            lambda checked=False: self._set_selected_priority()
        )
        set_affinity.triggered.connect(
            lambda checked=False: self._set_selected_affinity()
        )
        end_process.triggered.connect(
            lambda checked=False: self._end_selected_process()
        )
        wait_states.triggered.connect(lambda checked=False: self._show_thread_wait_states())
        create_dump.triggered.connect(lambda checked=False: self._create_core_dump())
        if service_name:
            go_to_service.triggered.connect(
                lambda checked=False, unit=service_name:
                self.go_to_service_requested.emit(unit)
            )
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _show_thread_wait_states(self) -> None:
        process_id = self._selected_pid()
        process = self._processes.get(process_id) if process_id is not None else None
        if process is None:
            return
        try:
            dialog = ThreadWaitDialog(process, self)
        except ProcessInspectionError as error:
            QMessageBox.warning(self, "Thread wait states", str(error))
            return
        dialog.exec()

    def _create_core_dump(self) -> None:
        process_id = self._selected_pid()
        process = self._processes.get(process_id) if process_id is not None else None
        if process is None or process.pid == os.getpid() or self._core_dump_process is not None:
            return

        directory_name = QFileDialog.getExistingDirectory(
            self, "Choose core dump folder", str(Path.home())
        )
        if not directory_name:
            return
        directory = Path(directory_name)
        try:
            command, output_path = prepare_core_dump(process, directory)
        except CoreDumpError as error:
            QMessageBox.warning(self, "Core dump unavailable", str(error))
            return

        answer = QMessageBox.warning(
            self,
            "Create core dump",
            f"Create a memory dump of {process.name} (PID {process.pid})?\n\n"
            f"The dump may be very large, can briefly pause the process, and may contain passwords, "
            f"tokens, documents, or other private memory. It will be saved in:\n{directory}\n\n"
            "Linux permissions apply; Task Manager will not request elevated access.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        # Re-check the PID immediately before starting gcore in case it exited or was reused.
        try:
            command, output_path = prepare_core_dump(process, directory)
        except CoreDumpError as error:
            QMessageBox.warning(self, "Core dump unavailable", str(error))
            return

        helper = QProcess(self)
        helper.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        helper.finished.connect(
            lambda exit_code, _status, child=helper, path=output_path, name=process.name:
            self._finish_core_dump(child, path, name, exit_code)
        )
        helper.errorOccurred.connect(
            lambda error, child=helper:
            self._handle_core_dump_error(child, error)
        )
        self._core_dump_process = helper
        helper.start(command[0], command[1:])

    def _finish_core_dump(
        self, helper: QProcess, output_path: Path, process_name: str, exit_code: int
    ) -> None:
        if self._core_dump_process is not helper:
            return
        output = bytes(helper.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
        self._core_dump_process = None
        helper.deleteLater()
        if exit_code == 0 and output_path.is_file():
            QMessageBox.information(
                self,
                "Core dump created",
                f"Created a core dump for {process_name}:\n{output_path}",
            )
        else:
            detail = output or f"gcore exited with code {exit_code}."
            QMessageBox.warning(self, "Core dump failed", detail)

    def _handle_core_dump_error(self, helper: QProcess, error: QProcess.ProcessError) -> None:
        if error != QProcess.ProcessError.FailedToStart or self._core_dump_process is not helper:
            return
        message = helper.errorString()
        self._core_dump_process = None
        helper.deleteLater()
        QMessageBox.warning(self, "Could not start gcore", message)

    def _set_selected_affinity(self) -> None:
        process_id = self._selected_pid()
        process = self._processes.get(process_id) if process_id is not None else None
        if process is None or process.pid == os.getpid() or process.started_at <= 0:
            return

        try:
            current_affinity = self.affinity_manager.current_affinity(
                process.pid, process.started_at
            )
        except ProcessAffinityIdentityChanged as error:
            QMessageBox.information(self, "Set affinity", str(error))
            return
        except psutil.NoSuchProcess:
            QMessageBox.information(self, "Set affinity", "The process has already exited.")
            return
        except psutil.AccessDenied:
            QMessageBox.warning(
                self,
                "Permission denied",
                "Linux did not allow Task Manager to read this process's CPU affinity.",
            )
            return
        except (psutil.Error, OSError, NotImplementedError) as error:
            QMessageBox.warning(self, "Could not read CPU affinity", str(error))
            return

        dialog = ProcessAffinityDialog(
            process.name,
            process.pid,
            self.affinity_manager.available_cpus(current_affinity),
            current_affinity,
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        target_affinity = dialog.selected_cpus

        try:
            self.affinity_manager.set_affinity(
                process.pid,
                process.started_at,
                current_affinity,
                target_affinity,
            )
        except psutil.AccessDenied:
            self._start_privileged_affinity_change(
                process, current_affinity, target_affinity
            )
            return
        except ProcessAffinityIdentityChanged as error:
            QMessageBox.information(self, "Set affinity", str(error))
        except psutil.NoSuchProcess:
            QMessageBox.information(self, "Set affinity", "The process has already exited.")
        except (psutil.Error, OSError, ValueError, NotImplementedError) as error:
            QMessageBox.warning(self, "Could not set CPU affinity", str(error))
        else:
            self.count_label.setText(
                "CPU affinity updated · CPUs " + ", ".join(map(str, target_affinity))
            )
        self.refresh_requested.emit()

    def _start_privileged_affinity_change(
        self,
        process: ProcessRecord,
        expected_affinity: tuple[int, ...],
        target_affinity: tuple[int, ...],
    ) -> None:
        command = self.affinity_manager.privileged_set_command(
            process.pid,
            process.started_at,
            expected_affinity,
            target_affinity,
        )
        if command is None:
            QMessageBox.warning(
                self,
                "Authentication unavailable",
                "This system does not provide pkexec, so it cannot authorize this affinity change.",
            )
            return

        helper = QProcess(self)
        self._pending_affinity_change = (
            process.pid,
            process.started_at,
            expected_affinity,
            target_affinity,
            helper,
        )

        def finish_affinity_change(exit_code, _exit_status) -> None:
            self._finish_privileged_affinity_change(
                process.pid, process.started_at, target_affinity, helper, exit_code
            )

        helper.finished.connect(finish_affinity_change)
        helper.errorOccurred.connect(
            lambda error: self._handle_affinity_process_error(helper, error)
        )
        helper.start(command[0], command[1:])

    def _finish_privileged_affinity_change(
        self,
        pid: int,
        started_at: float,
        target_affinity: tuple[int, ...],
        helper: QProcess,
        exit_code: int,
    ) -> None:
        if (
            self._pending_affinity_change is None
            or self._pending_affinity_change[4] is not helper
        ):
            return
        self._pending_affinity_change = None

        if exit_code == 0:
            self.count_label.setText(
                "CPU affinity updated · CPUs " + ", ".join(map(str, target_affinity))
            )
            self.refresh_requested.emit()
            return

        messages = {
            3: "The process exited or its PID changed while authentication was open.",
            4: "CPU affinity changed elsewhere. No new affinity was applied.",
            5: "The selected CPU set was empty or invalid.",
        }
        message = messages.get(exit_code)
        if message is None:
            message = bytes(helper.readAllStandardError()).decode(errors="replace").strip()
        if not message:
            message = "Authentication was cancelled or Linux rejected the affinity change."
        QMessageBox.warning(self, "Could not set CPU affinity", message)
        self.refresh_requested.emit()

    def _handle_affinity_process_error(self, helper: QProcess, error) -> None:
        if error != QProcess.ProcessError.FailedToStart:
            return
        if (
            self._pending_affinity_change is None
            or self._pending_affinity_change[4] is not helper
        ):
            return
        self._pending_affinity_change = None
        QMessageBox.warning(
            self,
            "Could not start authentication",
            helper.errorString(),
        )

    def _set_selected_priority(self) -> None:
        process_id = self._selected_pid()
        process = self._processes.get(process_id) if process_id is not None else None
        if (
            process is None
            or process.pid == os.getpid()
            or process.started_at <= 0
            or process.nice is None
        ):
            return

        dialog = ProcessPriorityDialog(process, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        target_nice = dialog.nice_value

        try:
            self.priority_manager.set_priority(
                process.pid,
                process.started_at,
                process.nice,
                target_nice,
            )
        except psutil.AccessDenied:
            self._start_privileged_priority_change(process, target_nice)
            return
        except ProcessPriorityIdentityChanged as error:
            QMessageBox.information(self, "Set priority", str(error))
        except psutil.NoSuchProcess:
            QMessageBox.information(self, "Set priority", "The process has already exited.")
        except (psutil.Error, OSError, ValueError) as error:
            QMessageBox.warning(self, "Could not set priority", str(error))
        else:
            self.count_label.setText(
                f"Priority updated · Linux nice value {target_nice}"
            )
        self.refresh_requested.emit()

    def _start_privileged_priority_change(
        self, process: ProcessRecord, target_nice: int
    ) -> None:
        command = self.priority_manager.privileged_set_command(
            process.pid,
            process.started_at,
            int(process.nice),
            target_nice,
        )
        if command is None:
            QMessageBox.warning(
                self,
                "Authentication unavailable",
                "This system does not provide pkexec, so it cannot authorize this priority change.",
            )
            return

        helper = QProcess(self)
        self._pending_priority_change = (
            process.pid,
            process.started_at,
            int(process.nice),
            target_nice,
            helper,
        )

        def finish_priority_change(exit_code, _exit_status) -> None:
            self._finish_privileged_priority_change(
                process.pid, process.started_at, target_nice, helper, exit_code
            )

        helper.finished.connect(finish_priority_change)
        helper.errorOccurred.connect(
            lambda error: self._handle_priority_process_error(helper, error)
        )
        helper.start(command[0], command[1:])

    def _finish_privileged_priority_change(
        self,
        pid: int,
        started_at: float,
        target_nice: int,
        helper: QProcess,
        exit_code: int,
    ) -> None:
        if (
            self._pending_priority_change is None
            or self._pending_priority_change[4] is not helper
        ):
            return
        self._pending_priority_change = None

        if exit_code == 0:
            self.count_label.setText(
                f"Priority updated · Linux nice value {target_nice}"
            )
            self.refresh_requested.emit()
            return

        messages = {
            3: "The process exited or its PID changed while authentication was open.",
            4: "The process priority changed elsewhere. No new priority was applied.",
            5: "The requested nice value was outside Linux's valid range.",
        }
        message = messages.get(exit_code)
        if message is None:
            message = bytes(helper.readAllStandardError()).decode(errors="replace").strip()
        if not message:
            message = "Authentication was cancelled or Linux rejected the priority change."
        QMessageBox.warning(self, "Could not set priority", message)
        self.refresh_requested.emit()

    def _handle_priority_process_error(self, helper: QProcess, error) -> None:
        if error != QProcess.ProcessError.FailedToStart:
            return
        if (
            self._pending_priority_change is None
            or self._pending_priority_change[4] is not helper
        ):
            return
        self._pending_priority_change = None
        QMessageBox.warning(
            self,
            "Could not start authentication",
            helper.errorString(),
        )

    def _end_selected_process(self) -> None:
        process_id = self._selected_pid()
        process = self._processes.get(process_id) if process_id is not None else None
        if process is None or process_id == os.getpid():
            return

        if self.confirm_before_end:
            answer = QMessageBox.question(
                self,
                "End process",
                f"End {process.name} (PID {process.pid})?\n\n"
                "This may cause unsaved work in that process to be lost.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        try:
            ended = terminate_process(process.pid, process.started_at)
        except ProcessIdentityChanged as error:
            QMessageBox.warning(self, "End process", str(error))
        except psutil.NoSuchProcess:
            QMessageBox.information(self, "End process", "The process has already exited.")
        except psutil.AccessDenied:
            QMessageBox.warning(
                self,
                "Permission denied",
                "Linux did not allow this account to end the selected process.",
            )
        except (psutil.Error, OSError) as error:
            QMessageBox.warning(self, "Could not end process", str(error))
        else:
            if not ended:
                QMessageBox.warning(
                    self,
                    "Process still running",
                    "The process did not exit after receiving SIGTERM.",
                )
        self.refresh_requested.emit()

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

    @staticmethod
    def _status_color(status: str) -> str:
        if status == "running":
            return COLORS["mint"]
        if status in {"stopped", "tracing-stop"}:
            return COLORS["amber"]
        if status in {"zombie", "dead"}:
            return COLORS["red"]
        return COLORS["muted"]
