"""Reusable neon-pastel widgets."""

from collections import deque
from typing import Any

from PySide6.QtCore import Qt, QPoint, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QSizePolicy,
    QWidget,
)

from .theme import COLORS, HISTORY_SIZE


class PageActions(QWidget):
    """Reusable search and overflow controls for a page toolbar."""

    search_changed = Signal(str)
    reload_requested = Signal()

    def __init__(
        self,
        placeholder: str = "Search this page",
        *,
        show_search: bool = True,
        more_callback=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.show_search = show_search
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.search_edit = QLineEdit(self)
        self.search_edit.setObjectName("search")
        self.search_edit.setPlaceholderText(placeholder)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(180)
        self.search_edit.setMaximumWidth(300)
        self.search_edit.setFixedHeight(36)
        self.search_edit.setToolTip("Filter this page")
        self.search_edit.textChanged.connect(self.search_changed)
        if show_search:
            layout.addWidget(self.search_edit)
            self.search_edit.hide()

        self.search_button = QPushButton("⌕", self)
        self.search_button.setFixedSize(36, 36)
        self.search_button.setStyleSheet(
            f"font-size: 17pt; color: {COLORS['cyan']}; padding: 0;"
        )
        self.search_button.setAccessibleName("Search this page")
        self.search_button.setToolTip("Search this page (Ctrl+F)")
        self.search_button.clicked.connect(self._toggle_search)
        if show_search:
            layout.addWidget(self.search_button)
        else:
            self.search_edit.hide()
            self.search_button.hide()

        self.more_button = QPushButton("•••", self)
        self.more_button.setFixedSize(40, 36)
        self.more_button.setStyleSheet("font-size: 10pt; padding: 0;")
        self.more_button.setAccessibleName("More page options")
        self.more_button.setToolTip("More options")
        if more_callback is not None:
            self.more_button.clicked.connect(more_callback)
        else:
            self.more_menu = QMenu(self)
            self.reload_action = None
            if show_search:
                self.more_menu.addAction("Search", self.focus_search)
            self.reload_action = self.more_menu.addAction(
                "Reload page", self.reload_requested.emit,
            )
            self.more_button.clicked.connect(self._show_more_menu)
        if more_callback is not None:
            self.reload_action = None
        layout.addWidget(self.more_button)

    def focus_search(self) -> None:
        if not self.show_search:
            return
        if self.search_edit.isHidden():
            self.search_edit.show()
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def clear_search(self, hide: bool = False) -> None:
        if not self.show_search:
            return
        if self.search_edit.text():
            self.search_edit.clear()
        if hide:
            self.search_edit.hide()

    def _toggle_search(self) -> None:
        if self.search_edit.isHidden():
            self.focus_search()
        else:
            self.clear_search(hide=True)

    def _show_more_menu(self) -> None:
        position = self.more_button.mapToGlobal(
            QPoint(0, self.more_button.height())
        )
        self.more_menu.exec(position)


class NavButton(QPushButton):
    def __init__(
        self,
        glyph: str,
        title: str,
        accent: str,
        *,
        expanded: bool = False,
    ) -> None:
        super().__init__()
        self.glyph = glyph
        self.title = title
        self.accent = accent
        self.setAccessibleName(title)
        self.setCheckable(True)
        self.set_navigation_expanded(expanded)

    def set_navigation_expanded(self, expanded: bool) -> None:
        """Switch between labeled sidebar rows and compact icon buttons."""
        self.setText(f"{self.glyph}   {self.title}" if expanded else self.glyph)
        self.setToolTip(self.title)
        if expanded:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            self.setFixedHeight(40)
            self.setStyleSheet(f"""
                QPushButton {{
                    color: {COLORS['muted']}; background: transparent; border: 0;
                    border-radius: 8px; text-align: left; padding: 0 11px;
                    font-weight: 500;
                }}
                QPushButton:hover {{ color: {self.accent}; background: {COLORS['surface_hover']}; }}
                QPushButton:checked {{ color: {self.accent}; background: {COLORS['selection']};
                    border-left: 3px solid {self.accent}; padding-left: 8px; font-weight: 600; }}
            """)
        else:
            self.setFixedSize(42, 42)
            self.setStyleSheet(f"""
                QPushButton {{
                    color: {COLORS['muted']}; background: transparent; border: 0;
                    border-radius: 10px; font-size: 17px; font-weight: 600;
                }}
                QPushButton:hover {{ color: {self.accent}; background: {COLORS['surface_hover']}; }}
                QPushButton:checked {{ color: {self.accent}; background: {COLORS['selection']};
                    border-left: 3px solid {self.accent}; }}
            """)


class MetricCard(QFrame):
    def __init__(self, title: str, accent: str) -> None:
        super().__init__()
        self.setStyleSheet(f"""
            QFrame {{ background: {COLORS['surface']}; border: 1px solid {COLORS['border']};
                border-radius: 10px; }}
            QLabel#metricTitle {{ color: {accent}; font-size: 9pt; font-weight: 600; border: 0; }}
            QLabel#metricValue {{ color: {COLORS['text']}; font-size: 18pt; font-weight: 700; border: 0; }}
            QLabel#metricNote {{ color: {COLORS['muted']}; font-size: 9pt; border: 0; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("metricTitle")
        self.value_label = QLabel("—")
        self.value_label.setObjectName("metricValue")
        self.note_label = QLabel("")
        self.note_label.setObjectName("metricNote")
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.note_label)

    def set_values(self, value: str, note: str) -> None:
        self.value_label.setText(value)
        self.note_label.setText(note)


class HistoryChart(QFrame):
    def __init__(self, title: str, accent: str, scale_cap: float | None = None) -> None:
        super().__init__()
        self.title = title
        self.accent = accent
        self.scale_cap = scale_cap
        self.values: deque[float] = deque(maxlen=HISTORY_SIZE)
        self.latest = "Waiting for data…"
        self.setMinimumHeight(175)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def add_sample(self, value: float, latest: str) -> None:
        self.values.append(max(float(value), 0.0))
        self.latest = latest
        self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.setBrush(QColor(COLORS["surface"]))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 9, 9)
        painter.setPen(QColor(COLORS["text"]))
        painter.drawText(14, 23, self.title)
        painter.setPen(QColor(self.accent))
        painter.drawText(
            self.width() - 150, 23, 136, 18,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            self.latest,
        )
        graph = self.rect().adjusted(16, 38, -16, -17)
        if graph.width() < 2 or graph.height() < 2:
            return
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        for index in range(4):
            y = graph.top() + index * graph.height() / 3
            painter.drawLine(int(graph.left()), int(y), int(graph.right()), int(y))
        values = list(self.values)
        if len(values) < 2:
            return
        ceiling = self.scale_cap or max(max(values) * 1.15, 1.0)
        ceiling = max(ceiling, 0.01)
        points = []
        for index, value in enumerate(values):
            x = graph.left() + index * graph.width() / (len(values) - 1)
            y = graph.bottom() - min(value / ceiling, 1.0) * graph.height()
            points.append(QPointF(x, y))
        painter.setPen(QPen(
            QColor(self.accent), 2.2, Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin,
        ))
        painter.drawPolyline(QPolygonF(points))
