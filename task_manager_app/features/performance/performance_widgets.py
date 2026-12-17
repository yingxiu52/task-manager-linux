"""Widgets used by the detailed Performance page."""

from __future__ import annotations

from collections.abc import Mapping
import math
from typing import Any

from PySide6.QtCore import Qt, QPointF, QRect
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QProgressBar, QVBoxLayout,
    QSizePolicy,
)

from ...ui.theme import COLORS, format_bytes, format_rate


class PerformanceSwitch(QPushButton):
    """Compact accessible toggle styled as a native switch."""

    def __init__(self, checked: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(48, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Show usage of logical CPUs")
        self.setToolTip("Show or hide charts for each logical CPU")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = self.rect().adjusted(1, 1, -1, -1)
        track_color = COLORS["cyan"] if self.isChecked() else COLORS["surface_hover"]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(track_color))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        inset = 4
        diameter = track.height() - inset * 2
        x = track.right() - inset - diameter if self.isChecked() else track.left() + inset
        painter.setBrush(QColor(COLORS["background"]))
        painter.drawEllipse(int(x), int(track.top() + inset), diameter, diameter)
        if self.hasFocus():
            painter.setPen(QPen(QColor(COLORS["lavender"]), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 14, 14)


class PerformanceSparkline(QFrame):
    """Small history preview used by logical CPU cards."""

    def __init__(self, color: str = "cyan", parent=None) -> None:
        super().__init__(parent)
        self.color = color
        self.samples: list[tuple[float, float]] = []
        self.now = 0.0
        self.maximum = 100.0
        self.setMinimumHeight(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_data(
        self,
        samples: list[tuple[float, float]],
        now: float,
        maximum: float = 100.0,
        color: str | None = None,
    ) -> None:
        self.samples = samples
        self.now = now
        self.maximum = max(float(maximum), 0.01)
        if color:
            self.color = color
        self.update()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        graph = self.rect().adjusted(2, 5, -2, -5)
        visible = [
            (timestamp, value) for timestamp, value in self.samples
            if self.now - timestamp <= 60.0
        ]
        if not visible:
            return
        points = []
        for timestamp, value in visible:
            age = max(self.now - timestamp, 0.0)
            x = graph.right() - min(age / 60.0, 1.0) * graph.width()
            y = graph.bottom() - min(max(value, 0.0), self.maximum) / self.maximum * graph.height()
            points.append(QPointF(x, y))
        painter.setPen(QPen(QColor(COLORS.get(self.color, self.color)), 2.0, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if len(points) > 1:
            painter.drawPolyline(QPolygonF(points))
        else:
            painter.drawPoint(points[0])


class LogicalCpuCard(QFrame):
    """Compact usage card for one logical CPU."""

    def __init__(self, cpu_number: int, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(150)
        self.setMinimumHeight(142)
        self.setStyleSheet(f"""
            QFrame {{ background: {COLORS['surface']}; border: 1px solid {COLORS['border']};
                border-radius: 12px; }}
            QLabel {{ border: 0; background: transparent; }}
            QLabel#cpuName {{ color: {COLORS['muted']}; font-size: 9pt; }}
            QLabel#cpuValue {{ color: {COLORS['text']}; font-size: 10pt; font-weight: 600; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 9)
        layout.setSpacing(5)
        self.graph = PerformanceSparkline()
        self.graph.setStyleSheet("background: transparent; border: 0;")
        self.name_label = QLabel(f"CPU {cpu_number}")
        self.name_label.setObjectName("cpuName")
        self.value_label = QLabel("0%")
        self.value_label.setObjectName("cpuValue")
        layout.addWidget(self.graph, 1)
        layout.addWidget(self.name_label)
        layout.addWidget(self.value_label)

    def set_data(self, series: list[dict], histories, now: float) -> None:
        if not series:
            return
        name = series[0]["name"]
        value = float(series[0].get("value", 0.0))
        self.value_label.setText(f"{value:.0f}%")
        self.graph.color = "cyan"
        self.graph.set_data(histories.get(name, []), now, 100.0)


class PerformanceResourcePreview(QFrame):
    """Sidebar resource row with its live summary and a miniature chart."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("resourcePreview")
        self.setStyleSheet(f"""
            QFrame#resourcePreview {{ background: transparent; border: 1px solid transparent;
                border-radius: 9px; }}
            QLabel {{ border: 0; background: transparent; }}
            QLabel#resourceName {{ color: {COLORS['text']}; font-size: 9pt; font-weight: 600; }}
            QLabel#resourceSummary {{ color: {COLORS['muted']}; font-size: 8pt; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 5, 9, 5)
        layout.setSpacing(2)
        self.name_label = QLabel()
        self.name_label.setObjectName("resourceName")
        self.summary_label = QLabel()
        self.summary_label.setObjectName("resourceSummary")
        self.graph = PerformanceSparkline()
        self.graph.setMinimumHeight(25)
        self.graph.setMaximumHeight(29)
        self.graph.setStyleSheet("background: transparent; border: 0;")
        layout.addWidget(self.name_label)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.graph)

    def set_selected(self, selected: bool) -> None:
        background = COLORS["selection"] if selected else "transparent"
        border = COLORS["cyan"] if selected else "transparent"
        self.setStyleSheet(f"""
            QFrame#resourcePreview {{ background: {background}; border: 1px solid {border};
                border-radius: 9px; }}
            QLabel {{ border: 0; background: transparent; }}
            QLabel#resourceName {{ color: {COLORS['text']}; font-size: 9pt; font-weight: 600; }}
            QLabel#resourceSummary {{ color: {COLORS['muted']}; font-size: 8pt; }}
        """)

    def update_resource(self, resource: dict, histories, now: float) -> None:
        self.name_label.setText(resource.get("name", "Resource"))
        self.summary_label.setText(resource.get("summary", ""))
        charts = resource.get("charts", [])
        if not charts:
            self.graph.set_data([], now)
            return
        chart = charts[0]
        series = chart.get("series", [])
        if not series:
            self.graph.set_data([], now)
            return
        current = series[0]
        values = histories.get(f"{resource['key']}::{chart['id']}", {}).get(current["name"], [])
        maximum = chart.get("maximum")
        if maximum is None:
            maximum = max((sample[1] for sample in values), default=1.0) * 1.15
        self.graph.set_data(values, now, maximum, current.get("color", "cyan"))


class PerformancePropertyRow(QFrame):
    """One text-only property row inside a grouped property panel."""

    def __init__(self, title: str, value: str, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(54)
        self.setStyleSheet(f"""
            QFrame {{ background: transparent; border: 0; border-radius: 0; }}
            QLabel#propertyTitle {{ color: {COLORS['muted']}; font-size: 8pt; border: 0; }}
            QLabel#propertyValue {{ color: {COLORS['text']}; font-size: 9pt; border: 0; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(1)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("propertyTitle")
        self.value_label = QLabel(value)
        self.value_label.setObjectName("propertyValue")
        self.value_label.setWordWrap(True)
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)


class PerformancePropertyList(QFrame):
    """Continuous bordered list with separators between property rows."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("performancePropertyList")
        self.setStyleSheet(f"""
            QFrame#performancePropertyList {{ background: {COLORS['surface']};
                border: 1px solid {COLORS['border']}; border-radius: 10px; }}
        """)
        self.rows_layout = QVBoxLayout(self)
        self.rows_layout.setContentsMargins(0, 2, 0, 2)
        self.rows_layout.setSpacing(0)
        self._has_row = False

    def add_property(self, title: str, value: str) -> PerformancePropertyRow:
        if self._has_row:
            divider = QFrame()
            divider.setFixedHeight(1)
            divider.setStyleSheet(f"background: {COLORS['border']}; border: 0;")
            self.rows_layout.addWidget(divider)
        row = PerformancePropertyRow(title, value)
        self.rows_layout.addWidget(row)
        self._has_row = True
        return row


class PerformanceGraph(QFrame):
    """A multi-series graph showing the previous 60 seconds of samples."""

    def __init__(
        self,
        title: str,
        unit: str,
        maximum: float | None = None,
        tick_step: float | None = None,
        auto_expand: bool = False,
    ) -> None:
        super().__init__()
        self.title = title
        self.unit = unit
        self.maximum = maximum
        self.tick_step = tick_step
        self.auto_expand = auto_expand
        self.series: list[dict] = []
        self.histories: Mapping[str, list[tuple[float, float]]] = {}
        self.now = 0.0
        self.setMinimumHeight(330)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_data(
        self,
        series: list[dict],
        histories: Mapping[str, list[tuple[float, float]]],
        now: float,
    ) -> None:
        self.series = series
        self.histories = histories
        self.now = now
        self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.setBrush(QColor(COLORS["background"]))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
        painter.setPen(QColor(COLORS["text"]))
        font_metrics = QFontMetrics(self.font())
        title_rect = QRect(14, 5, max(self.width() - 28, 0), 23)
        title = font_metrics.elidedText(
            self.title, Qt.TextElideMode.ElideRight, title_rect.width(),
        )
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title,
        )

        legend_x = 14
        legend_y = 39
        for series in self.series:
            remaining = self.width() - 14 - legend_x
            if remaining < 28:
                break
            item_width = min(font_metrics.horizontalAdvance(series["name"]) + 30, remaining)
            painter.setPen(QPen(QColor(series["color"]), 2))
            painter.drawLine(legend_x, legend_y + 9, legend_x + 12, legend_y + 9)
            label_rect = QRect(legend_x + 18, legend_y, max(item_width - 18, 0), 18)
            label = font_metrics.elidedText(
                series["name"], Qt.TextElideMode.ElideRight, label_rect.width(),
            )
            painter.setPen(QColor(COLORS["muted"]))
            painter.drawText(
                label_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
            legend_x += item_width + 12

        values = [
            value
            for series in self.series
            for _, value in self.histories.get(series["name"], [])
        ]
        ceiling = self.maximum
        if ceiling is None:
            ceiling = max(max(values, default=0.0) * 1.15, 1024.0)
        elif self.auto_expand and self.tick_step and values:
            observed = max(values)
            if observed > ceiling:
                ceiling = math.ceil(observed / self.tick_step) * self.tick_step
        ceiling = max(float(ceiling), 0.01)

        if self.tick_step and self.tick_step > 0:
            interval_count = max(1, math.ceil(ceiling / self.tick_step))
            axis_values = [
                min(index * self.tick_step, ceiling)
                for index in range(interval_count + 1)
            ]
            if not math.isclose(axis_values[-1], ceiling):
                axis_values.append(ceiling)
        else:
            axis_values = [ceiling * index / 4 for index in range(5)]
        axis_labels = [self._format_axis(value) for value in axis_values]
        axis_width = min(max(max(font_metrics.horizontalAdvance(label) for label in axis_labels) + 10, 48), 76)
        graph = self.rect().adjusted(axis_width + 10, 66, -14, -34)
        if graph.width() < 2 or graph.height() < 2:
            return
        painter.setFont(self.font())
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        for index, (axis_value, axis_label) in enumerate(zip(axis_values, axis_labels)):
            fraction = axis_value / ceiling
            y = graph.bottom() - fraction * graph.height()
            painter.drawLine(int(graph.left()), int(y), int(graph.right()), int(y))
            painter.drawText(
                QRect(4, int(y) - 8, axis_width, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                axis_label,
            )
        for index in range(1, 6):
            x = graph.left() + index * graph.width() / 6
            painter.drawLine(int(x), int(graph.top()), int(x), int(graph.bottom()))

        any_points = False
        for series in self.series:
            samples = self.histories.get(series["name"], [])
            visible = [(timestamp, value) for timestamp, value in samples if self.now - timestamp <= 60.0]
            if len(visible) < 2:
                continue
            points = []
            for timestamp, value in visible:
                age = max(self.now - timestamp, 0.0)
                x = graph.right() - min(age / 60.0, 1.0) * graph.width()
                y = graph.bottom() - min(max(value, 0.0) / ceiling, 1.0) * graph.height()
                points.append(QPointF(x, y))
            painter.setPen(QPen(
                QColor(series["color"]), 2.0, Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin,
            ))
            painter.drawPolyline(QPolygonF(points))
            any_points = True

        if not any_points:
            painter.setPen(QColor(COLORS["muted"]))
            painter.drawText(
                graph, Qt.AlignmentFlag.AlignCenter,
                "Collecting samples…",
            )

        painter.setPen(QColor(COLORS["muted"]))
        time_label_y = graph.bottom() + 4
        painter.drawText(
            QRect(graph.left(), time_label_y, max(graph.width() - 40, 0), 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "60 seconds ago",
        )
        painter.drawText(
            QRect(graph.right() - 38, time_label_y, 38, 18),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "now",
        )

    def _format_axis(self, value: float) -> str:
        if self.unit == "percent":
            return f"{value:.0f}%"
        if self.unit == "bytes":
            return format_bytes(value)
        return format_rate(value)


class PerformanceMetric(QFrame):
    """Small detail tile for one hardware or utilization value."""

    def __init__(self, title: str, value: str) -> None:
        super().__init__()
        self.setStyleSheet(f"""
            QFrame {{ background: {COLORS['surface']}; border: 1px solid {COLORS['border']};
                border-radius: 8px; }}
            QLabel#metricTitle {{ color: {COLORS['muted']}; font-size: 8pt; border: 0; }}
            QLabel#metricValue {{ color: {COLORS['text']}; font-size: 10pt; font-weight: 600; border: 0; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(1)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("metricTitle")
        self.value_label = QLabel(value)
        self.value_label.setObjectName("metricValue")
        self.value_label.setWordWrap(True)
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)


class MemoryComposition(QFrame):
    """Two-part used/available memory bar, based on guest RAM."""

    def __init__(self) -> None:
        super().__init__()
        self.setStyleSheet(f"""
            QFrame {{ background: {COLORS['surface']}; border: 1px solid {COLORS['border']};
                border-radius: 8px; }}
            QLabel {{ color: {COLORS['muted']}; border: 0; }}
            QProgressBar {{ background: {COLORS['background']}; border: 1px solid {COLORS['border']};
                border-radius: 5px; text-align: center; }}
            QProgressBar::chunk {{ background: {COLORS['lavender']}; border-radius: 4px; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 10)
        layout.setSpacing(7)
        self.heading = QLabel("Memory composition")
        self.bar = QProgressBar()
        self.bar.setObjectName("composition")
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.legend = QLabel("")
        layout.addWidget(self.heading)
        layout.addWidget(self.bar)
        layout.addWidget(self.legend)

    def set_values(self, used: int, available: int, total: int, percent: float) -> None:
        self.bar.setValue(max(0, min(int(percent), 100)))
        self.legend.setText(
            f"In use  {format_bytes(used)}     ·     Available  {format_bytes(available)}"
            f"     ·     Total  {format_bytes(total)}"
        )
