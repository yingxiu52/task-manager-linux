"""Processes page: process table, search filtering, and toolbar."""

import os
from pathlib import Path

import psutil
from PySide6.QtCore import QEvent, QPoint, QProcess, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QMenu,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QHeaderView,
)
from ...ui.theme import COLORS, format_bytes, format_rate
from .efficiency_manager import (
    EfficiencyModeUnavailable,
    ProcessEfficiencyManager,
    ProcessPriorityChanged,
)
from ...core.monitor import ProcessRecord, SystemSnapshot
from .process_control import (
    ProcessIdentityChanged,
    ProtectedProcessInTree,
    capture_process_tree,
    terminate_process,
    terminate_process_tree,
)
from .process_properties_dialog import ProcessPropertiesDialog
from .process_tree import ancestors_of, build_process_tree, flatten_process_tree
from .run_task_dialog import RunTaskDialog
from ...ui.widgets import PageActions


class SortItem(QTableWidgetItem):
    def __init__(self, text: str, sort_value=None) -> None:
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        left = self.data(Qt.ItemDataRole.UserRole + 1)
        right = other.data(Qt.ItemDataRole.UserRole + 1)
        if left is None:
            left = self.data(Qt.ItemDataRole.UserRole)
        if right is None:
            right = other.data(Qt.ItemDataRole.UserRole)
        if left is not None and right is not None:
            try:
                return float(left) < float(right)
            except (TypeError, ValueError):
                pass
        return self.text().casefold() < other.text().casefold()


class ProcessHeader(QHeaderView):
    """Table header that reveals a status-filter dropdown affordance on hover."""

    def __init__(self, parent=None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._hovered_section = -1
        self.setMouseTracking(True)

    def mouseMoveEvent(self, event) -> None:
        section = self.logicalIndexAt(event.position().toPoint())
        if section != self._hovered_section:
            self._hovered_section = section
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered_section = -1
        self.viewport().update()
        super().leaveEvent(event)

    def paintSection(self, painter, rect, logical_index: int) -> None:
        super().paintSection(painter, rect, logical_index)
        if logical_index == 1 and self._hovered_section == 1:
            painter.save()
            painter.setPen(QColor(COLORS["cyan"]))
            arrow_rect = rect.adjusted(rect.width() - 25, 0, -3, 0)
            painter.drawText(arrow_rect, Qt.AlignmentFlag.AlignCenter, "▾")
            painter.restore()


class ProcessesPage(QWidget):
    refresh_requested = Signal()
    go_to_details_requested = Signal(int)
    COLUMNS = ["Name", "Status", "CPU", "Memory", "Disk", "Network"]

    def __init__(self) -> None:
        super().__init__()
        self._search_text = ""
        self._status_filter: str | None = None
        self._sort_column: int | None = None
        self._sort_order = Qt.SortOrder.DescendingOrder
        self._processes_by_pid: dict[int, ProcessRecord] = {}
        self._group_by_name = True
        self._view_mode = "grouped"
        self._expanded_groups: dict[str, bool] = {}
        self._expanded_tree: dict[int, bool] = {}
        self._tree_children: dict[int, list[ProcessRecord]] = {}
        self._tree_parent_by_pid: dict[int, int | None] = {}
        self._tree_search_matches: set[int] = set()
        self._tree_search_ancestors: set[int] = set()
        self._latest_processes: list[ProcessRecord] = []
        self._latest_system: SystemSnapshot | None = None
        self.confirm_before_end = True
        self.efficiency_manager = ProcessEfficiencyManager()
        self._pending_efficiency_restore: tuple[int, float, QProcess] | None = None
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
        bar.setContentsMargins(18, 0, 18, 0)
        bar.setSpacing(8)
        title = QLabel("Processes")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        bar.addWidget(title)
        bar.addStretch(1)

        self.run_button = QPushButton("＋  Run New Task")
        self.run_button.clicked.connect(lambda checked=False: self._open_run_task_dialog())
        bar.addWidget(self.run_button)

        self.page_actions = PageActions(
            "Type a name, username, or PID to search",
            more_callback=self._show_menu,
            parent=toolbar,
        )
        self.page_actions.search_edit.setMinimumWidth(150)
        self.page_actions.search_edit.setMaximumWidth(260)
        self.page_actions.search_changed.connect(self.set_search)
        self.page_actions.reload_requested.connect(self.refresh_requested.emit)
        self.search_edit = self.page_actions.search_edit
        self.search_button = self.page_actions.search_button
        self.more_button = self.page_actions.more_button
        bar.addWidget(self.page_actions)
        root.addWidget(toolbar)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeader(ProcessHeader(self.table))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(True)
        self.table.setSortingEnabled(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemClicked.connect(self._handle_group_click)
        self.table.viewport().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.table.viewport().installEventFilter(self)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(31)
        self.table.horizontalHeader().setMinimumHeight(48)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        header = self.table.horizontalHeader()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.setToolTip(
            "Hover over Status to reveal its filter. Click CPU, Memory or Disk to sort."
        )
        header.sectionClicked.connect(self._handle_header_section_clicked)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(1, 108)
        for column in range(2, len(self.COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.table, 1)

        footer = QWidget()
        footer.setStyleSheet(
            f"background: {COLORS['surface']}; border-top: 1px solid {COLORS['border']};"
        )
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(17, 7, 17, 7)
        live = QLabel("●")
        live.setStyleSheet(f"color: {COLORS['mint']};")
        footer_layout.addWidget(live)
        self.count_label = QLabel("Loading processes…")
        self.count_label.setStyleSheet(f"color: {COLORS['muted']};")
        footer_layout.addWidget(self.count_label)
        footer_layout.addStretch(1)
        refresh_label = QLabel("Live data · refresh interval is set in Settings")
        refresh_label.setStyleSheet(f"color: {COLORS['muted']};")
        footer_layout.addWidget(refresh_label)
        root.addWidget(footer)

    def _show_menu(self) -> None:
        menu = QMenu(self)
        refresh = menu.addAction("Refresh Now")
        refresh.triggered.connect(self.refresh_requested.emit)
        menu.addSeparator()
        group_by_menu = menu.addMenu("Group by")
        for label, mode in (
            ("Grouped by Name", "grouped"),
            ("Process Tree", "tree"),
            ("Flat List", "flat"),
        ):
            action = group_by_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(mode == self._view_mode)
            action.triggered.connect(
                lambda checked=False, selected_mode=mode:
                self._set_view_mode(selected_mode)
            )
        menu.addSeparator()
        expand_all = menu.addAction("Expand All")
        collapse_all = menu.addAction("Collapse All")
        can_expand = self._view_mode in {"grouped", "tree"}
        expand_all.setEnabled(can_expand)
        collapse_all.setEnabled(can_expand)
        expand_all.triggered.connect(lambda checked=False: self._set_all_expanded(True))
        collapse_all.triggered.connect(lambda checked=False: self._set_all_expanded(False))
        menu.addSeparator()
        about = menu.addAction("About Task Manager")
        about.triggered.connect(
            lambda: QMessageBox.about(self, "About Task Manager", "A lightweight Ubuntu task manager prototype.")
        )
        menu.exec(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))

    def _handle_header_section_clicked(self, column: int) -> None:
        if column == 1:
            self._show_status_filter_menu()
            return
        if column not in (2, 3, 4):
            return

        if self._sort_column == column:
            self._sort_order = (
                Qt.SortOrder.AscendingOrder
                if self._sort_order == Qt.SortOrder.DescendingOrder
                else Qt.SortOrder.DescendingOrder
            )
        else:
            self._sort_column = column
            self._sort_order = Qt.SortOrder.DescendingOrder

        header = self.table.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.setSortIndicator(column, self._sort_order)
        if self._latest_system is not None:
            self.update_data(self._latest_processes, self._latest_system)

    def _show_status_filter_menu(self) -> None:
        menu = QMenu(self)
        all_statuses = menu.addAction("All statuses")
        all_statuses.setCheckable(True)
        all_statuses.setChecked(self._status_filter is None)
        all_statuses.triggered.connect(lambda checked=False: self._set_status_filter(None))

        statuses = {process.status for process in self._latest_processes}
        if self._status_filter is not None:
            statuses.add(self._status_filter)
        if statuses:
            menu.addSeparator()
        for status in sorted(statuses, key=lambda value: self._status_label(value)[0].casefold()):
            label, _color = self._status_label(status)
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(status == self._status_filter)
            action.triggered.connect(
                lambda checked=False, value=status: self._set_status_filter(value)
            )

        header = self.table.horizontalHeader()
        anchor = QPoint(header.sectionViewportPosition(1), header.height())
        menu.exec(header.viewport().mapToGlobal(anchor))

    def _set_status_filter(self, status: str | None) -> None:
        self._status_filter = status
        if self._latest_system is not None:
            self.update_data(self._latest_processes, self._latest_system)

    def _status_filtered_processes(
        self, processes: list[ProcessRecord]
    ) -> list[ProcessRecord]:
        if self._status_filter is None:
            return list(processes)
        wanted = self._status_filter.casefold()
        return [process for process in processes if process.status.casefold() == wanted]

    @staticmethod
    def _metric_value(process: ProcessRecord, column: int) -> float:
        if column == 2:
            return float(process.cpu_percent)
        if column == 3:
            return float(process.memory_bytes)
        if column == 4:
            return float(process.disk_rate) if process.disk_rate is not None else -1.0
        return 0.0

    def _sort_processes(self, processes: list[ProcessRecord]) -> list[ProcessRecord]:
        if self._sort_column not in (2, 3, 4):
            return sorted(
                processes,
                key=lambda process: (
                    0 if process.status.casefold() == "running" else 1,
                    process.status.casefold(),
                    process.name.casefold(),
                    process.pid,
                ),
            )

        ordered = sorted(
            processes,
            key=lambda process: (process.status.casefold(), process.name.casefold(), process.pid),
        )
        ordered.sort(
            key=lambda process: self._metric_value(process, self._sort_column),
            reverse=self._sort_order == Qt.SortOrder.DescendingOrder,
        )
        # Keep active processes first while sorting the selected metric within each status group.
        ordered.sort(key=lambda process: process.status.casefold() != "running")
        return ordered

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
        name_item = self.table.item(row, 0)
        if name_item is None:
            return
        self.table.setCurrentItem(name_item)
        self.table.selectRow(row)
        process = self._selected_process()
        if process is None:
            return

        can_manage = (
            process.pid != os.getpid()
            and process.started_at > 0
            and self._pending_efficiency_restore is None
        )
        menu = QMenu(self)
        end_task = menu.addAction("End Task")
        end_tree = menu.addAction("End process tree")
        end_task.setEnabled(can_manage)
        end_tree.setEnabled(can_manage)
        menu.addSeparator()
        efficient = self.efficiency_manager.is_enabled(process.pid, process.started_at)
        efficiency = menu.addAction(
            "Turn Off Efficiency Mode" if efficient else "Efficiency Mode"
        )
        efficiency.setEnabled(can_manage)
        menu.addSeparator()
        go_to_details = menu.addAction("Go to details")
        open_location = menu.addAction("Open executable location")
        properties = menu.addAction("Properties")
        end_task.triggered.connect(lambda checked=False: self._end_selected_process())
        end_tree.triggered.connect(lambda checked=False: self._end_selected_process_tree())
        efficiency.triggered.connect(lambda checked=False: self._toggle_efficiency_mode())
        go_to_details.triggered.connect(
            lambda checked=False: self.go_to_details_requested.emit(process.pid)
        )
        open_location.triggered.connect(lambda checked=False: self._open_executable_location())
        properties.triggered.connect(lambda checked=False: self._show_process_properties())
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _show_process_properties(self) -> None:
        process = self._selected_process()
        if process is None:
            return
        ProcessPropertiesDialog(process, self).exec()

    def _open_executable_location(self) -> None:
        process = self._selected_process()
        if process is None or process.started_at <= 0:
            return

        try:
            live_process = psutil.Process(process.pid)
            if abs(live_process.create_time() - process.started_at) > 0.01:
                raise ProcessIdentityChanged("The PID now belongs to a different process.")
            executable = live_process.exe()
        except ProcessIdentityChanged as error:
            QMessageBox.warning(self, "Open executable location", str(error))
            return
        except psutil.NoSuchProcess:
            QMessageBox.information(
                self, "Open executable location", "The process has already exited."
            )
            return
        except psutil.AccessDenied:
            QMessageBox.warning(
                self,
                "Permission denied",
                "Linux did not allow Task Manager to read this executable path.",
            )
            return
        except (psutil.Error, OSError) as error:
            QMessageBox.warning(self, "Could not read executable path", str(error))
            return

        if not executable:
            QMessageBox.information(
                self, "Open executable location", "This process has no accessible executable path."
            )
            return
        folder = Path(executable).parent
        if not folder.is_dir():
            QMessageBox.information(
                self,
                "Open executable location",
                f"The executable folder is not available: {folder}",
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            QMessageBox.warning(
                self,
                "Could not open folder",
                "Ubuntu did not open the executable folder.",
            )

    def set_search(self, text: str) -> None:
        self._search_text = text.strip().casefold()
        if self._view_mode == "grouped" and self._search_text and self._latest_system is not None:
            changed = False
            for group_key, members in self._group_processes().items():
                if len(members) > 1 and not self._expanded_groups.get(group_key, True):
                    if any(self._process_matches_search(process) for process in members):
                        self._expanded_groups[group_key] = True
                        changed = True
            if changed:
                self._update_grouped_data(
                    self._status_filtered_processes(self._latest_processes),
                    self._latest_system,
                )
                return
        if self._view_mode == "tree" and self._latest_system is not None:
            self.update_data(self._latest_processes, self._latest_system)
            return
        self._apply_filter()

    def focus_search(self) -> None:
        self.page_actions.focus_search()

    def clear_search(self, hide: bool = False) -> None:
        self.page_actions.clear_search(hide=hide)

    def set_confirm_before_end(self, enabled: bool) -> None:
        self.confirm_before_end = bool(enabled)

    def _open_run_task_dialog(self) -> None:
        dialog = RunTaskDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_requested.emit()

    def update_data(self, processes: list[ProcessRecord], system: SystemSnapshot) -> None:
        self.efficiency_manager.prune_finished()
        self._latest_processes = processes
        self._latest_system = system
        self._processes_by_pid = {process.pid: process for process in processes}
        self.table.setHorizontalHeaderLabels([
            "Name",
            "Status",
            f"CPU\n{system.cpu_percent:.0f}%",
            f"Memory\n{format_bytes(system.memory_used)} / {format_bytes(system.memory_total)}",
            f"Disk\n{format_rate(system.disk_rate)}",
            f"Network\n{format_rate(system.network_rate)}",
        ])

        visible_processes = self._status_filtered_processes(processes)
        if self._view_mode == "grouped":
            self._update_grouped_data(visible_processes, system)
        elif self._view_mode == "tree":
            self._update_tree_data(visible_processes)
        else:
            self._update_ungrouped_data(visible_processes)

    def _update_ungrouped_data(self, processes: list[ProcessRecord]) -> None:
        selected = self._selected_process()
        selected_pid = selected.pid if selected else None
        scroll_position = self.table.verticalScrollBar().value()

        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(0)
        for process in self._sort_processes(processes):
            row = self.table.rowCount()
            self.table.insertRow(row)
            name_item = SortItem(process.name)
            name_item.setData(Qt.ItemDataRole.UserRole, process.pid)
            name_item.setData(Qt.ItemDataRole.UserRole + 1, process.name.casefold())
            name_item.setToolTip(
                f"{process.name}\nPID: {process.pid}\nUser: {process.username}\n{process.command}".strip()
            )
            self.table.setItem(row, 0, name_item)

            status, color = self._status_label(process.status)
            if self.efficiency_manager.is_enabled(process.pid, process.started_at):
                status = f"{status} · Efficient"
                color = COLORS["lavender"]
            self._set_cell(row, 1, status, status.casefold(), color)
            self._set_cell(row, 2, f"{process.cpu_percent:.1f}%", process.cpu_percent)
            self._set_cell(row, 3, format_bytes(process.memory_bytes), process.memory_bytes)
            disk_text = format_rate(process.disk_rate) if process.disk_rate is not None else "—"
            self._set_cell(
                row, 4, disk_text,
                process.disk_rate if process.disk_rate is not None else -1,
            )
            self._set_cell(
                row, 5, "—", -1,
                tooltip="Per-process network rates are not exposed by psutil on Linux.",
            )
        self.table.setUpdatesEnabled(True)

        status_suffix = (
            f" · {self._status_label(self._status_filter)[0]}"
            if self._status_filter is not None else ""
        )
        self.count_label.setText(f"{len(processes)} processes{status_suffix}")
        if selected_pid is not None:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item and item.data(Qt.ItemDataRole.UserRole) == selected_pid:
                    self.table.setCurrentItem(item)
                    self.table.selectRow(row)
                    break
        self.table.verticalScrollBar().setValue(scroll_position)
        self._apply_filter()

    def _set_view_mode(self, mode: str) -> None:
        if mode not in {"grouped", "tree", "flat"} or mode == self._view_mode:
            return
        selected = self._selected_process()
        selected_pid = selected.pid if selected else None
        self._view_mode = str(mode)
        self._group_by_name = self._view_mode == "grouped"
        if self._latest_system is not None:
            self.update_data(self._latest_processes, self._latest_system)
            if selected_pid is not None:
                for row in range(self.table.rowCount()):
                    item = self.table.item(row, 0)
                    if item and item.data(Qt.ItemDataRole.UserRole) == selected_pid:
                        self.table.setCurrentItem(item)
                        self.table.selectRow(row)
                        break

    def _set_all_expanded(self, expanded: bool) -> None:
        if self._view_mode == "grouped":
            for group_key, members in self._group_processes().items():
                if len(members) > 1:
                    self._expanded_groups[group_key] = expanded
        elif self._view_mode == "tree":
            for pid, children in self._tree_children.items():
                if children:
                    self._expanded_tree[pid] = expanded
        if self._latest_system is not None:
            self.update_data(self._latest_processes, self._latest_system)

    def _group_processes(self) -> dict[str, list[ProcessRecord]]:
        groups: dict[str, list[ProcessRecord]] = {}
        for process in self._status_filtered_processes(self._latest_processes):
            groups.setdefault(process.name.casefold(), []).append(process)
        return groups

    def _process_matches_search(self, process: ProcessRecord) -> bool:
        text = (
            f"{process.name} {process.pid} {process.username} {process.command} "
            f"{process.status}"
        ).casefold()
        return self._search_text in text

    def _update_grouped_data(
        self, processes: list[ProcessRecord], system: SystemSnapshot
    ) -> None:
        selected = self._selected_process()
        selected_pid = selected.pid if selected else None
        scroll_position = self.table.verticalScrollBar().value()
        groups: dict[str, list[ProcessRecord]] = {}
        for process in processes:
            groups.setdefault(process.name.casefold(), []).append(process)

        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(0)
        if self._sort_column in (2, 3, 4):
            descending = self._sort_order == Qt.SortOrder.DescendingOrder

            def group_sort_key(group_key: str):
                members = groups[group_key]
                priority = 0 if any(
                    process.status.casefold() == "running" for process in members
                ) else 1
                metric_total = sum(
                    self._metric_value(process, self._sort_column)
                    for process in members
                )
                return (
                    priority,
                    -metric_total if descending else metric_total,
                    group_key,
                )

            group_keys = sorted(groups, key=group_sort_key)
        else:
            group_keys = sorted(
                groups,
                key=lambda group_key: (
                    0 if any(
                        process.status.casefold() == "running"
                        for process in groups[group_key]
                    ) else 1,
                    group_key,
                ),
            )

        for group_key in group_keys:
            members = self._sort_processes(groups[group_key])
            if len(members) > 1:
                self._add_group_row(group_key, members)
                if self._expanded_groups.get(group_key, True):
                    for process in members:
                        self._add_grouped_process_row(process)
            else:
                self._add_grouped_process_row(members[0])
        self.table.setUpdatesEnabled(True)

        status_suffix = (
            f" · {self._status_label(self._status_filter)[0]}"
            if self._status_filter is not None else ""
        )
        self.count_label.setText(
            f"{len(processes)} processes · Grouped by name{status_suffix}"
        )
        self._apply_filter()
        if selected_pid is not None:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item and item.data(Qt.ItemDataRole.UserRole) == selected_pid:
                    self.table.setCurrentItem(item)
                    self.table.selectRow(row)
                    break
        self.table.verticalScrollBar().setValue(scroll_position)

    def _update_tree_data(self, processes: list[ProcessRecord]) -> None:
        selected = self._selected_process()
        selected_pid = selected.pid if selected else None
        scroll_position = self.table.verticalScrollBar().value()

        roots, children, parent_by_pid = build_process_tree(processes)
        roots = self._sort_processes(roots)
        children = {
            process_id: self._sort_processes(members)
            for process_id, members in children.items()
        }
        self._tree_children = children
        self._tree_parent_by_pid = parent_by_pid

        if self._search_text:
            self._tree_search_matches = {
                process.pid for process in processes
                if self._process_matches_search(process)
            }
            self._tree_search_ancestors = ancestors_of(
                self._tree_search_matches, parent_by_pid
            )
            for process_id in self._tree_search_ancestors:
                self._expanded_tree[process_id] = True
        else:
            self._tree_search_matches.clear()
            self._tree_search_ancestors.clear()

        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(0)
        for process, depth, has_children, expanded in flatten_process_tree(
            processes, roots, children, self._expanded_tree
        ):
            self._add_tree_process_row(process, depth, has_children, expanded)
        self.table.setUpdatesEnabled(True)

        status_suffix = (
            f" · {self._status_label(self._status_filter)[0]}"
            if self._status_filter is not None else ""
        )
        self.count_label.setText(f"{len(processes)} processes · Process tree{status_suffix}")
        self._apply_filter()
        if selected_pid is not None:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item and item.data(Qt.ItemDataRole.UserRole) == selected_pid:
                    if not self.table.isRowHidden(row):
                        self.table.setCurrentItem(item)
                        self.table.selectRow(row)
                    break
        self.table.verticalScrollBar().setValue(scroll_position)

    def _add_tree_process_row(
        self,
        process: ProcessRecord,
        depth: int,
        has_children: bool,
        expanded: bool,
    ) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        marker = ("▾ " if expanded else "▸ ") if has_children else "  "
        indent = "    " * depth
        name_item = SortItem(
            f"{indent}{marker}{process.name} (PID {process.pid})",
            process.name.casefold(),
        )
        name_item.setData(Qt.ItemDataRole.UserRole, process.pid)
        name_item.setData(Qt.ItemDataRole.UserRole + 1, process.name.casefold())
        name_item.setData(Qt.ItemDataRole.UserRole + 2, "tree")
        name_item.setData(Qt.ItemDataRole.UserRole + 3, process.pid)
        name_item.setToolTip(
            f"{process.name}\nPID: {process.pid}\nParent PID: "
            f"{process.parent_pid if process.parent_pid is not None else 'Unknown'}\n"
            f"User: {process.username}\n{process.command}".strip()
        )
        if has_children:
            name_item.setForeground(QColor(COLORS["cyan"]))
            font = QFont(name_item.font())
            font.setBold(True)
            name_item.setFont(font)
        self.table.setItem(row, 0, name_item)

        status, color = self._status_label(process.status)
        if self.efficiency_manager.is_enabled(process.pid, process.started_at):
            status = f"{status} · Efficient"
            color = COLORS["lavender"]
        self._set_cell(row, 1, status, status.casefold(), color)
        self._set_cell(row, 2, f"{process.cpu_percent:.1f}%", process.cpu_percent)
        self._set_cell(row, 3, format_bytes(process.memory_bytes), process.memory_bytes)
        disk_text = format_rate(process.disk_rate) if process.disk_rate is not None else "—"
        self._set_cell(
            row, 4, disk_text,
            process.disk_rate if process.disk_rate is not None else -1,
        )
        self._set_cell(
            row, 5, "—", -1,
            tooltip="Per-process network rates are not exposed by psutil on Linux.",
        )

    def _add_group_row(self, group_key: str, members: list[ProcessRecord]) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        expanded = self._expanded_groups.get(group_key, True)
        arrow = "▾" if expanded else "▸"
        name = members[0].name
        name_item = SortItem(f"{arrow}  {name} ({len(members)})", name.casefold())
        name_item.setData(Qt.ItemDataRole.UserRole, None)
        name_item.setData(Qt.ItemDataRole.UserRole + 1, name.casefold())
        name_item.setData(Qt.ItemDataRole.UserRole + 2, "group")
        name_item.setData(Qt.ItemDataRole.UserRole + 3, group_key)
        name_item.setToolTip("\n".join(
            f"{member.name} · PID {member.pid} · {member.username} · {member.command}"
            for member in members
        ))
        font = QFont(name_item.font())
        font.setBold(True)
        name_item.setFont(font)
        name_item.setForeground(QColor(COLORS["cyan"]))
        name_item.setBackground(QColor(COLORS["table_group"]))
        self.table.setItem(row, 0, name_item)

        disk_rates = [member.disk_rate for member in members if member.disk_rate is not None]
        disk_total = sum(disk_rates) if disk_rates else None
        self._set_group_cell(row, 1, f"{len(members)} processes", COLORS["muted"])
        self._set_group_cell(row, 2, f"{sum(member.cpu_percent for member in members):.1f}%")
        memory_total = sum(member.memory_bytes for member in members)
        self._set_group_cell(row, 3, format_bytes(memory_total))
        self._set_group_cell(
            row, 4, format_rate(disk_total) if disk_total is not None else "—"
        )
        self._set_group_cell(row, 5, "—", tooltip="Network usage is shown for the whole system.")

    def _set_group_cell(
        self, row: int, column: int, text: str, foreground: str | None = None,
        tooltip: str | None = None,
    ) -> None:
        item = SortItem(text)
        if foreground:
            item.setForeground(QColor(foreground))
        item.setBackground(QColor(COLORS["table_group"]))
        if tooltip:
            item.setToolTip(tooltip)
        if column > 1:
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(row, column, item)

    def _add_grouped_process_row(self, process: ProcessRecord) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        name_item = SortItem(f"   {process.name} (PID {process.pid})", process.name.casefold())
        name_item.setData(Qt.ItemDataRole.UserRole, process.pid)
        name_item.setData(Qt.ItemDataRole.UserRole + 1, process.name.casefold())
        name_item.setToolTip(
            f"{process.name}\nPID: {process.pid}\nUser: {process.username}\n{process.command}".strip()
        )
        self.table.setItem(row, 0, name_item)
        status, color = self._status_label(process.status)
        if self.efficiency_manager.is_enabled(process.pid, process.started_at):
            status = f"{status} · Efficient"
            color = COLORS["lavender"]
        self._set_cell(row, 1, status, status.casefold(), color)
        self._set_cell(row, 2, f"{process.cpu_percent:.1f}%", process.cpu_percent)
        self._set_cell(row, 3, format_bytes(process.memory_bytes), process.memory_bytes)
        disk_text = format_rate(process.disk_rate) if process.disk_rate is not None else "—"
        self._set_cell(
            row, 4, disk_text,
            process.disk_rate if process.disk_rate is not None else -1,
        )
        self._set_cell(
            row, 5, "—", -1,
            tooltip="Per-process network rates are not exposed by psutil on Linux.",
        )

    def _handle_group_click(self, item: QTableWidgetItem) -> None:
        name_item = self.table.item(item.row(), 0)
        if name_item is None:
            return

        row_kind = name_item.data(Qt.ItemDataRole.UserRole + 2)
        if self._view_mode == "grouped" and row_kind == "group":
            group_key = str(name_item.data(Qt.ItemDataRole.UserRole + 3))
            self._expanded_groups[group_key] = not self._expanded_groups.get(group_key, True)
        elif self._view_mode == "tree" and row_kind == "tree":
            process_id = int(name_item.data(Qt.ItemDataRole.UserRole + 3))
            if not self._tree_children.get(process_id):
                return
            self._expanded_tree[process_id] = not self._expanded_tree.get(process_id, True)
        else:
            return

        if self._latest_system is not None:
            self.update_data(self._latest_processes, self._latest_system)

    def _selected_process(self) -> ProcessRecord | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        process_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        return self._processes_by_pid.get(int(process_id)) if process_id is not None else None

    def _toggle_efficiency_mode(self) -> None:
        process = self._selected_process()
        if process is None or process.pid == os.getpid() or process.started_at <= 0:
            return

        if self.efficiency_manager.is_enabled(process.pid, process.started_at):
            try:
                self.efficiency_manager.disable(process.pid, process.started_at)
            except psutil.AccessDenied:
                self._start_privileged_restore(process)
                return
            except ProcessPriorityChanged as error:
                QMessageBox.information(self, "Efficiency mode", str(error))
            except psutil.NoSuchProcess:
                QMessageBox.information(self, "Efficiency mode", "The process has already exited.")
            except (psutil.Error, OSError) as error:
                QMessageBox.warning(self, "Could not disable efficiency mode", str(error))
            self.refresh_requested.emit()
            return

        try:
            nice_value = self.efficiency_manager.enable(process.pid, process.started_at)
        except EfficiencyModeUnavailable as error:
            QMessageBox.warning(self, "Efficiency mode unavailable", str(error))
        except ProcessPriorityChanged as error:
            QMessageBox.warning(self, "Efficiency mode", str(error))
        except psutil.AccessDenied:
            QMessageBox.warning(
                self,
                "Permission denied",
                "Linux did not allow this account to lower the selected process priority.",
            )
        except psutil.NoSuchProcess:
            QMessageBox.information(self, "Efficiency mode", "The process has already exited.")
        except (psutil.Error, OSError) as error:
            QMessageBox.warning(self, "Could not enable efficiency mode", str(error))
        else:
            self.count_label.setText(
                f"Efficiency mode enabled · Linux nice value {nice_value}"
            )
        self.refresh_requested.emit()

    def _start_privileged_restore(self, process: ProcessRecord) -> None:
        command = self.efficiency_manager.privileged_restore_command(
            process.pid, process.started_at
        )
        if command is None:
            QMessageBox.warning(
                self,
                "Authentication unavailable",
                "This system does not provide pkexec, so Task Manager cannot restore the previous priority.",
            )
            return

        helper = QProcess(self)
        self._pending_efficiency_restore = (process.pid, process.started_at, helper)
        def finish_restore(exit_code, _exit_status) -> None:
            self._finish_privileged_restore(
                process.pid, process.started_at, helper, exit_code
            )

        helper.finished.connect(finish_restore)
        helper.errorOccurred.connect(
            lambda error, child=helper:
            self._handle_restore_process_error(child, error)
        )
        helper.start(command[0], command[1:])

    def _finish_privileged_restore(
        self, pid: int, started_at: float, helper: QProcess, exit_code: int
    ) -> None:
        if not self._pending_efficiency_restore:
            return
        if self._pending_efficiency_restore[2] is not helper:
            return

        self._pending_efficiency_restore = None
        if exit_code == 0:
            self.efficiency_manager.forget_restored(pid, started_at)
            self.count_label.setText("Efficiency mode disabled · previous priority restored")
            self.refresh_requested.emit()
            return

        if exit_code in (3, 4):
            self.efficiency_manager.forget_restored(pid, started_at)
            message = (
                "The process changed or exited while authentication was open."
                if exit_code == 3
                else "The process priority changed outside Task Manager, so it was left unchanged."
            )
            QMessageBox.information(self, "Efficiency mode", message)
            self.refresh_requested.emit()
            return

        error_text = bytes(helper.readAllStandardError()).decode(errors="replace").strip()
        message = error_text or (
            "Authentication was cancelled or Linux could not restore the process priority."
        )
        QMessageBox.warning(self, "Could not disable efficiency mode", message)
        self.refresh_requested.emit()

    def _handle_restore_process_error(self, helper: QProcess, error) -> None:
        if error != QProcess.ProcessError.FailedToStart:
            return
        if not self._pending_efficiency_restore or self._pending_efficiency_restore[2] is not helper:
            return

        self._pending_efficiency_restore = None
        QMessageBox.warning(
            self,
            "Could not start authentication",
            helper.errorString(),
        )

    def _end_selected_process(self) -> None:
        process = self._selected_process()
        if process is None or process.pid == os.getpid():
            return

        if self.confirm_before_end:
            answer = QMessageBox.question(
                self,
                "End task",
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
            QMessageBox.warning(self, "End task", str(error))
        except psutil.NoSuchProcess:
            QMessageBox.information(self, "End task", "The process has already exited.")
        except psutil.AccessDenied:
            QMessageBox.warning(
                self,
                "Permission denied",
                "Linux did not allow this account to end the selected process.",
            )
        except (psutil.Error, OSError) as error:
            QMessageBox.warning(self, "Could not end task", str(error))
        else:
            if not ended:
                QMessageBox.warning(
                    self,
                    "Process still running",
                    "The process did not exit after receiving SIGTERM.",
                )
        self.refresh_requested.emit()

    def _end_selected_process_tree(self) -> None:
        process = self._selected_process()
        if process is None or process.pid == os.getpid() or process.started_at <= 0:
            return

        try:
            snapshot = capture_process_tree(
                process.pid,
                process.started_at,
                protected_pid=os.getpid(),
            )
        except ProtectedProcessInTree as error:
            QMessageBox.warning(self, "End process tree", str(error))
            return
        except ProcessIdentityChanged as error:
            QMessageBox.warning(self, "End process tree", str(error))
            self.refresh_requested.emit()
            return
        except psutil.NoSuchProcess:
            QMessageBox.information(self, "End process tree", "The process has already exited.")
            self.refresh_requested.emit()
            return
        except psutil.AccessDenied:
            QMessageBox.warning(
                self,
                "Permission denied",
                "Linux did not allow Task Manager to inspect every child process.",
            )
            return
        except (psutil.Error, OSError) as error:
            QMessageBox.warning(self, "Could not inspect process tree", str(error))
            return

        child_count = len(snapshot.entries) - 1
        answer = QMessageBox.warning(
            self,
            "End process tree",
            f"End {process.name} (PID {process.pid}) and its {child_count} child process(es)?\n\n"
            "This can close unsaved work in any of those applications.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            result = terminate_process_tree(snapshot)
        except ProcessIdentityChanged as error:
            QMessageBox.warning(self, "End process tree", str(error))
        except psutil.AccessDenied:
            QMessageBox.warning(
                self,
                "Permission denied",
                "Linux did not allow Task Manager to end every process in the tree.",
            )
        except (psutil.Error, OSError) as error:
            QMessageBox.warning(self, "Could not end process tree", str(error))
        else:
            if result.denied_pids or result.remaining_pids:
                details = []
                if result.denied_pids:
                    details.append("Permission denied for PID(s): " + ", ".join(map(str, result.denied_pids)))
                if result.remaining_pids:
                    details.append("Still running: PID(s) " + ", ".join(map(str, result.remaining_pids)))
                QMessageBox.warning(
                    self,
                    "Some processes remain",
                    f"Ended {result.ended_count} process(es).\n\n" + "\n".join(details),
                )
            else:
                self.count_label.setText(f"Ended {result.ended_count} process(es) in the tree")
        self.refresh_requested.emit()

    def _set_cell(self, row: int, column: int, text: str, sort_value=None,
                  foreground: str | None = None, tooltip: str | None = None) -> None:
        item = self.table.item(row, column)
        if item is None:
            item = SortItem(text, sort_value)
            self.table.setItem(row, column, item)
        else:
            item.setText(text)
            item.setData(Qt.ItemDataRole.UserRole, sort_value)
        if foreground:
            item.setForeground(QColor(foreground))
        if tooltip:
            item.setToolTip(tooltip)
        if column > 1:
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _status_label(self, status: str) -> tuple[str, str]:
        mapping = {
            "running": ("Running", COLORS["mint"]),
            "sleeping": ("Sleeping", COLORS["muted"]),
            "disk-sleep": ("Disk sleep", COLORS["lavender"]),
            "stopped": ("Stopped", COLORS["amber"]),
            "tracing-stop": ("Tracing stop", COLORS["amber"]),
            "zombie": ("Zombie", COLORS["red"]),
            "dead": ("Dead", COLORS["red"]),
            "idle": ("Idle", COLORS["muted"]),
        }
        return mapping.get(status, (status.title(), COLORS["muted"]))

    def _apply_filter(self) -> None:
        visible = 0
        visible_tree_ids = self._tree_search_matches | self._tree_search_ancestors
        for row in range(self.table.rowCount()):
            name_item = self.table.item(row, 0)
            if name_item is None:
                continue
            pid = name_item.data(Qt.ItemDataRole.UserRole)
            if self._view_mode == "tree" and self._search_text:
                hidden = pid not in visible_tree_ids
            else:
                status_item = self.table.item(row, 1)
                haystack = (
                    f"{name_item.text()} {pid or ''} {name_item.toolTip()} "
                    f"{status_item.text() if status_item else ''}"
                ).casefold()
                hidden = bool(self._search_text and self._search_text not in haystack)
            self.table.setRowHidden(row, hidden)
            if not hidden:
                visible += 1
        if self._search_text:
            status_suffix = (
                f" · {self._status_label(self._status_filter)[0]}"
                if self._status_filter is not None else ""
            )
            if self._group_by_name:
                matching = sum(
                    self._process_matches_search(process)
                    for process in self._status_filtered_processes(self._latest_processes)
                )
                self.count_label.setText(
                    f"{matching} matching processes · Grouped by name{status_suffix}"
                )
            elif self._view_mode == "tree":
                self.count_label.setText(
                    f"{len(self._tree_search_matches)} matching processes · Process tree{status_suffix}"
                )
            else:
                self.count_label.setText(f"{visible} matching processes{status_suffix}")
