"""Detailed, resource-by-resource Performance page."""

from collections import deque
import time

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...ui.theme import COLORS
from ...core.monitor import SystemSnapshot
from .performance_monitor import PerformanceMonitor
from .performance_widgets import (
    LogicalCpuCard,
    MemoryComposition,
    PerformanceGraph,
    PerformancePropertyList,
    PerformancePropertyRow,
    PerformanceResourcePreview,
    PerformanceSwitch,
)
from ...ui.widgets import PageActions


class PerformancePage(QWidget):
    """Show a selectable resource list and detailed live metrics for each item."""

    refresh_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.monitor = PerformanceMonitor()
        self.resources: dict[str, dict] = {}
        self._list_keys: list[str] = []
        self._selected_key: str | None = None
        self._histories: dict[str, dict[str, deque]] = {}
        self._history_keys: set[str] = set()
        self._active_signature: tuple | None = None
        self._graph_widgets: dict[str, QWidget] = {}
        self._metric_widgets: dict[str, PerformancePropertyRow] = {}
        self._resource_previews: dict[str, PerformanceResourcePreview] = {}
        self._resource_panel_expanded = True
        self._show_logical_cpus = True
        self._cpu_switch: PerformanceSwitch | None = None
        self._cpu_total_container: QWidget | None = None
        self._cpu_core_container: QWidget | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 15, 18, 14)
        root.setSpacing(12)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Performance")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        title_row.addWidget(title)
        self.collapsed_resource_button = QPushButton("☷  ‹")
        self.collapsed_resource_button.setFixedSize(58, 32)
        self.collapsed_resource_button.setStyleSheet(f"""
            QPushButton {{ color: {COLORS['muted']}; background: {COLORS['surface']};
                border: 1px solid {COLORS['border']}; border-radius: 7px;
                padding: 2px 6px; font-size: 11pt; }}
            QPushButton:hover {{ color: {COLORS['cyan']}; background: {COLORS['surface_hover']}; }}
        """)
        self.collapsed_resource_button.setAccessibleName("Collapse performance resources")
        self.collapsed_resource_button.setToolTip("Hide performance resources")
        self.collapsed_resource_button.clicked.connect(self._toggle_resource_panel)
        title_row.addWidget(self.collapsed_resource_button)
        title_row.addStretch(1)
        self.page_actions = PageActions(show_search=False, parent=self)
        self.page_actions.reload_requested.connect(self.refresh_requested.emit)
        title_row.addWidget(self.page_actions)
        root.addLayout(title_row)

        content = QHBoxLayout()
        content.setSpacing(12)
        root.addLayout(content, 1)

        self.resource_panel = QFrame()
        self.resource_panel.setFixedWidth(228)
        self.resource_panel.setStyleSheet(f"""
            QFrame {{ background: {COLORS['surface']}; border: 1px solid {COLORS['border']};
                border-radius: 9px; }}
            QLabel#resourceHeading {{ color: {COLORS['muted']}; font-size: 9pt; font-weight: 700;
                border: 0; }}
            QListWidget {{ background: transparent; border: 0; outline: 0; padding: 4px; }}
            QListWidget::item {{ color: {COLORS['text']}; padding: 0; border: 1px solid transparent;
                border-radius: 7px; }}
            QListWidget::item:hover {{ background: {COLORS['surface_hover']}; }}
            QListWidget::item:selected {{ background: {COLORS['selection']};
                border: 1px solid {COLORS['cyan']}; color: {COLORS['text']}; }}
        """)
        panel_layout = QVBoxLayout(self.resource_panel)
        panel_layout.setContentsMargins(8, 10, 8, 10)
        panel_layout.setSpacing(7)
        resource_header = QHBoxLayout()
        resource_header.setContentsMargins(0, 0, 0, 0)
        self.resource_heading = QLabel("Resources")
        self.resource_heading.setObjectName("resourceHeading")
        resource_header.addWidget(self.resource_heading, 1)
        panel_layout.addLayout(resource_header)
        self.resource_list = QListWidget()
        self.resource_list.setSpacing(3)
        self.resource_list.currentItemChanged.connect(self._on_resource_selected)
        panel_layout.addWidget(self.resource_list, 1)
        content.addWidget(self.resource_panel)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.detail_host = QWidget()
        self.detail_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.detail_layout = QVBoxLayout(self.detail_host)
        self.detail_layout.setContentsMargins(0, 0, 4, 8)
        self.detail_layout.setSpacing(12)
        self.scroll.setWidget(self.detail_host)
        content.addWidget(self.scroll, 1)

    def update_data(self, _system: SystemSnapshot) -> None:
        resources = self.monitor.sample(_system)
        now = time.monotonic()
        self._store_history(resources, now)
        self.resources = {resource["key"]: resource for resource in resources}
        self._sync_resource_list(resources)
        self._update_resource_previews(resources, now)
        if self._selected_key in self.resources:
            resource = self.resources[self._selected_key]
            signature = self._signature(resource)
            if signature != self._active_signature:
                self._render_resource(resource)
            self._update_details(resource, now)

    @staticmethod
    def _signature(resource: dict) -> tuple:
        return (
            resource.get("key"),
            tuple((
                chart.get("id"), chart.get("title"), chart.get("unit"),
                chart.get("maximum"), chart.get("tick_step"), chart.get("auto_expand"),
            ) for chart in resource.get("charts", [])),
            tuple(metric["label"] for metric in resource.get("metrics", [])),
            tuple(metric["label"] for metric in resource.get("sensors", [])),
            bool(resource.get("composition")),
        )

    def _store_history(self, resources: list[dict], now: float) -> None:
        live_keys = set()
        for resource in resources:
            for chart in resource.get("charts", []):
                history_key = f"{resource['key']}::{chart['id']}"
                live_keys.add(history_key)
                series_history = self._histories.setdefault(history_key, {})
                live_names = {series["name"] for series in chart.get("series", [])}
                for series in chart.get("series", []):
                    values = series_history.setdefault(series["name"], deque(maxlen=100))
                    values.append((now, float(series.get("value", 0.0))))
                    while values and now - values[0][0] > 60.0:
                        values.popleft()
                for old_name in set(series_history) - live_names:
                    del series_history[old_name]
        for stale_key in self._history_keys - live_keys:
            self._histories.pop(stale_key, None)
        self._history_keys = live_keys

    def _sync_resource_list(self, resources: list[dict]) -> None:
        keys = [resource["key"] for resource in resources]
        if keys != self._list_keys:
            previous = self._selected_key
            was_blocked = self.resource_list.blockSignals(True)
            self.resource_list.clear()
            self._resource_previews.clear()
            for resource in resources:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, resource["key"])
                item.setToolTip(f"{resource['name']}\n{resource['summary']}")
                item.setSizeHint(self._resource_item_size())
                self.resource_list.addItem(item)
                preview = PerformanceResourcePreview()
                self.resource_list.setItemWidget(item, preview)
                self._resource_previews[resource["key"]] = preview
            self._list_keys = keys
            target = keys.index(previous) if previous in keys else (0 if keys else -1)
            self.resource_list.setCurrentRow(target)
            self.resource_list.blockSignals(was_blocked)
            selected = self.resource_list.currentItem()
            key = selected.data(Qt.ItemDataRole.UserRole) if selected else None
            if key != self._selected_key:
                self._selected_key = key
                if key in self.resources:
                    self._render_resource(self.resources[key])
        else:
            for row, resource in enumerate(resources):
                item = self.resource_list.item(row)
                item.setToolTip(f"{resource['name']}\n{resource['summary']}")
                item.setSizeHint(self._resource_item_size())

    def _update_resource_previews(self, resources: list[dict], now: float) -> None:
        current = self.resource_list.currentItem()
        for resource in resources:
            preview = self._resource_previews.get(resource["key"])
            if preview:
                preview.update_resource(resource, self._histories, now)
                preview.set_selected(
                    current is not None
                    and current.data(Qt.ItemDataRole.UserRole) == resource["key"]
                )

    @staticmethod
    def _resource_text(resource: dict, compact: bool = False) -> str:
        if not compact:
            return f"{resource['name']}\n{resource['summary']}"
        kind = resource.get("kind")
        if kind == "cpu":
            return "CPU"
        if kind == "memory":
            return "RAM"
        if kind == "disk":
            name = resource.get("name", "")
            disk_number = name.split(" ·", 1)[0].removeprefix("Disk ")
            return f"D{disk_number}" if disk_number.isdigit() else "DISK"
        if kind == "network":
            return "WIFI" if resource.get("name", "").startswith("Wi-Fi") else "ETH"
        if kind == "gpu":
            return "GPU"
        return "•"

    def _resource_item_size(self) -> QSize:
        return QSize(194, 88) if self._resource_panel_expanded else QSize(46, 46)

    def _toggle_resource_panel(self) -> None:
        self._resource_panel_expanded = not self._resource_panel_expanded
        expanded = self._resource_panel_expanded
        self.resource_panel.setFixedWidth(228)
        self.resource_panel.setVisible(expanded)
        self.collapsed_resource_button.setText("☷  ‹" if expanded else "☷  ›")
        action = "Collapse" if expanded else "Expand"
        self.collapsed_resource_button.setAccessibleName(
            f"{action} performance resources"
        )
        self.collapsed_resource_button.setToolTip(
            "Hide performance resources" if expanded else "Show performance resources"
        )
        self._sync_resource_item_display()

    def _sync_resource_item_display(self) -> None:
        for row in range(self.resource_list.count()):
            item = self.resource_list.item(row)
            key = item.data(Qt.ItemDataRole.UserRole)
            resource = self.resources.get(key)
            if resource is None:
                continue
            item.setText("")
            preview = self._resource_previews.get(key)
            if preview:
                preview.setVisible(self._resource_panel_expanded)
            item.setSizeHint(self._resource_item_size())

    def _on_resource_selected(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if current is None:
            return
        key = current.data(Qt.ItemDataRole.UserRole)
        self._update_resource_previews(list(self.resources.values()), time.monotonic())
        if key == self._selected_key:
            return
        self._selected_key = key
        resource = self.resources.get(key)
        if resource:
            self._render_resource(resource)
            self._update_details(resource, time.monotonic())

    def _render_resource(self, resource: dict) -> None:
        self._clear_layout(self.detail_layout)
        self._graph_widgets.clear()
        self._metric_widgets.clear()
        self._sensor_widgets = {}
        self._composition = None
        self._cpu_switch = None
        self._cpu_total_container = None
        self._cpu_core_container = None
        self._title_label = QLabel()
        self._title_label.setStyleSheet("font-size: 20pt; font-weight: 500;")
        self._hardware_label = QLabel()
        self._hardware_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._hardware_label.setWordWrap(True)
        self._hardware_label.setStyleSheet(f"color: {COLORS['muted']}; font-size: 10pt;")
        header = QHBoxLayout()
        header.addWidget(self._title_label, 2)
        header.addWidget(self._hardware_label, 3)
        self.detail_layout.addLayout(header)

        is_cpu = resource.get("kind") == "cpu"
        charts = list(resource.get("charts", []))
        logical_charts = [
            chart for chart in charts
            if chart.get("id", "").startswith("logical-cpu-")
        ] if is_cpu else []
        if logical_charts:
            options_title = QLabel("Options")
            options_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
            self.detail_layout.addWidget(options_title)

            option_card = QFrame()
            option_card.setStyleSheet(f"""
                QFrame {{ background: {COLORS['surface']}; border: 1px solid {COLORS['border']};
                    border-radius: 11px; }}
                QLabel {{ color: {COLORS['text']}; border: 0; background: transparent; }}
            """)
            option_row = QHBoxLayout(option_card)
            option_row.setContentsMargins(14, 9, 14, 9)
            option_label = QLabel("Show usage of logical CPUs")
            option_label.setToolTip("Display one live chart for each virtual CPU visible to Ubuntu")
            self._cpu_switch = PerformanceSwitch(self._show_logical_cpus)
            self._cpu_switch.toggled.connect(self._set_cpu_logical_mode)
            option_row.addWidget(option_label, 1)
            option_row.addWidget(self._cpu_switch)
            self.detail_layout.addWidget(option_card)

        composition = resource.get("composition")
        if charts or composition:
            usage_title = QLabel("Usage")
            usage_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
            self.detail_layout.addWidget(usage_title)

        if resource.get("kind") == "disk":
            chart_order = {"transfer-rate": 0, "active-time": 1}
            charts.sort(key=lambda chart: chart_order.get(chart.get("id"), 2))
        if is_cpu and charts:
            total_chart = next((chart for chart in charts if chart.get("id") == "utilization"), None)
            if total_chart:
                self._cpu_total_container = QWidget()
                total_layout = QVBoxLayout(self._cpu_total_container)
                total_layout.setContentsMargins(0, 0, 0, 0)
                total_layout.setSpacing(0)
                graph = PerformanceGraph(
                    total_chart["title"], total_chart["unit"],
                    total_chart.get("maximum"), total_chart.get("tick_step"),
                    total_chart.get("auto_expand", False),
                )
                self._graph_widgets[f"{resource['key']}::{total_chart['id']}"] = graph
                total_layout.addWidget(graph)
                self.detail_layout.addWidget(self._cpu_total_container)

            self._cpu_core_container = QWidget()
            core_grid = QGridLayout(self._cpu_core_container)
            core_grid.setContentsMargins(0, 0, 0, 0)
            core_grid.setHorizontalSpacing(10)
            core_grid.setVerticalSpacing(10)
            for index, chart in enumerate(logical_charts):
                card = LogicalCpuCard(index + 1)
                graph_key = f"{resource['key']}::{chart['id']}"
                self._graph_widgets[graph_key] = card
                core_grid.addWidget(card, index // 3, index % 3)
            for column in range(min(len(logical_charts), 3)):
                core_grid.setColumnStretch(column, 1)
            self.detail_layout.addWidget(self._cpu_core_container)
            self._set_cpu_logical_mode(self._show_logical_cpus)
        elif charts:
            chart_grid = QGridLayout()
            chart_grid.setSpacing(10)
            chart_grid.setContentsMargins(0, 0, 0, 0)
            chart_grid.setColumnStretch(0, 1)
            chart_grid.setColumnStretch(1, 1)
            if resource.get("kind") == "disk":
                for row in range(len(charts)):
                    chart_grid.setRowStretch(row, 1)
            self.detail_layout.addLayout(chart_grid)
            for index, chart in enumerate(charts):
                graph = PerformanceGraph(
                    chart["title"],
                    chart["unit"],
                    chart.get("maximum"),
                    chart.get("tick_step"),
                    chart.get("auto_expand", False),
                )
                graph_key = f"{resource['key']}::{chart['id']}"
                self._graph_widgets[graph_key] = graph
                if len(charts) == 1:
                    chart_grid.addWidget(graph, 0, 0, 1, 2)
                elif resource.get("kind") == "disk":
                    chart_grid.addWidget(graph, index, 0, 1, 2)
                else:
                    chart_grid.addWidget(graph, index // 2, index % 2)
        if composition:
            self._composition = MemoryComposition()
            self.detail_layout.addWidget(self._composition)
        sensors = resource.get("sensors", [])
        if sensors:
            sensor_title = QLabel("Sensors")
            sensor_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
            self.detail_layout.addWidget(sensor_title)
            sensor_list = PerformancePropertyList()
            self.detail_layout.addWidget(sensor_list)
            for sensor in sensors:
                row = sensor_list.add_property(sensor["label"], sensor["value"])
                self._sensor_widgets[sensor["label"]] = row
        if resource.get("metrics"):
            section_title = QLabel("Properties")
            section_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
            self.detail_layout.addWidget(section_title)
            properties = PerformancePropertyList()
            self.detail_layout.addWidget(properties)
            for metric in resource["metrics"]:
                row = properties.add_property(metric["label"], metric["value"])
                self._metric_widgets[metric["label"]] = row
        self.detail_layout.addStretch(1)
        self._active_signature = self._signature(resource)
        self._update_details(resource, time.monotonic())

    def _set_cpu_logical_mode(self, show_logical: bool) -> None:
        self._show_logical_cpus = show_logical
        if self._cpu_total_container is not None:
            self._cpu_total_container.setVisible(not show_logical)
        if self._cpu_core_container is not None:
            self._cpu_core_container.setVisible(show_logical)

    def _update_details(self, resource: dict, now: float) -> None:
        if not hasattr(self, "_title_label"):
            return
        self._title_label.setText(resource["name"].split(" · ", 1)[0])
        self._hardware_label.setText(resource.get("hardware", ""))
        for metric in resource.get("metrics", []):
            widget = self._metric_widgets.get(metric["label"])
            if widget:
                widget.set_value(metric["value"])
        for sensor in resource.get("sensors", []):
            widget = self._sensor_widgets.get(sensor["label"])
            if widget:
                widget.set_value(sensor["value"])
        composition = resource.get("composition")
        if composition and self._composition:
            self._composition.set_values(
                composition["used"], composition["available"],
                composition["total"], composition["percent"],
            )
        for chart in resource.get("charts", []):
            graph_key = f"{resource['key']}::{chart['id']}"
            graph = self._graph_widgets.get(graph_key)
            history = self._histories.get(graph_key, {})
            if graph:
                graph.set_data(chart["series"], history, now)

    @classmethod
    def _clear_layout(cls, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            child_layout = item.layout()
            if widget:
                widget.deleteLater()
            elif child_layout:
                cls._clear_layout(child_layout)  # type: ignore[arg-type]
                child_layout.deleteLater()
