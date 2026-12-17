"""Settings page for refresh, window behavior, and process confirmations."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...ui.theme import COLORS
from ...core.preferences import AppPreferences
from ...ui.widgets import PageActions


class SettingsPage(QWidget):
    preferences_changed = Signal()

    def __init__(self, preferences: AppPreferences) -> None:
        super().__init__()
        self.preferences = preferences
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
        title = QLabel("Settings")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        bar.addWidget(title)
        bar.addStretch(1)
        self.page_actions = PageActions("Search settings", parent=toolbar)
        self.page_actions.search_changed.connect(self.set_search)
        self.page_actions.reload_requested.connect(self.refresh)
        bar.addWidget(self.page_actions)
        root.addWidget(toolbar)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(24, 20, 24, 20)
        content_layout.setSpacing(12)

        general_card, general_layout = self._make_card("General", COLORS["cyan"])
        form = QFormLayout()
        form.setHorizontalSpacing(26)
        form.setVerticalSpacing(14)

        self.default_page_combo = QComboBox()
        self.default_page_combo.setStyleSheet(self._combo_style())
        for page in AppPreferences.DEFAULT_PAGES:
            label = {
                "Startup apps": "Startup Apps",
                "App history": "App History",
            }.get(page, page)
            self.default_page_combo.addItem(label, page)
        index = self.default_page_combo.findData(self.preferences.default_page)
        self.default_page_combo.setCurrentIndex(max(index, 0))
        self.default_page_combo.currentIndexChanged.connect(self._save_default_page)
        form.addRow("Default start page", self.default_page_combo)

        self.refresh_combo = QComboBox()
        self.refresh_combo.setStyleSheet(self._combo_style())
        refresh_options = (
            ("Paused · manual refresh only", 0),
            ("High · 0.75 seconds", 750),
            ("Normal · 1.5 seconds", 1500),
            ("Low · 3 seconds", 3000),
        )
        for label, interval_ms in refresh_options:
            self.refresh_combo.addItem(label, interval_ms)
        interval_index = self.refresh_combo.findData(self.preferences.refresh_interval_ms)
        self.refresh_combo.setCurrentIndex(max(interval_index, 0))
        self.refresh_combo.currentIndexChanged.connect(self._save_refresh_interval)
        form.addRow("Refresh speed", self.refresh_combo)
        general_layout.addLayout(form)

        separator = QFrame()
        separator.setFixedHeight(1)
        separator.setStyleSheet(f"background: {COLORS['border']}; border: 0;")
        general_layout.addWidget(separator)

        self.confirm_end_checkbox = QCheckBox("Ask before ending a process")
        self.confirm_end_checkbox.setChecked(self.preferences.confirm_end_process)
        self.confirm_end_checkbox.setStyleSheet(self._checkbox_style())
        self.confirm_end_checkbox.toggled.connect(self._save_confirm_end)
        general_layout.addWidget(self.confirm_end_checkbox)
        content_layout.addWidget(general_card)

        window_card, window_layout = self._make_card("Window and Appearance", COLORS["cyan"])
        self.always_on_top_checkbox = QCheckBox("Keep Task Manager above other windows")
        self.always_on_top_checkbox.setChecked(self.preferences.always_on_top)
        self.always_on_top_checkbox.setStyleSheet(self._checkbox_style())
        self.always_on_top_checkbox.toggled.connect(self._save_always_on_top)
        window_layout.addWidget(self.always_on_top_checkbox)

        self.start_maximized_checkbox = QCheckBox("Open maximized when the app starts")
        self.start_maximized_checkbox.setChecked(self.preferences.start_maximized)
        self.start_maximized_checkbox.setStyleSheet(self._checkbox_style())
        self.start_maximized_checkbox.toggled.connect(self._save_start_maximized)
        window_layout.addWidget(self.start_maximized_checkbox)

        self.sidebar_collapsed_checkbox = QCheckBox(
            "Start with the navigation sidebar collapsed"
        )
        self.sidebar_collapsed_checkbox.setChecked(self.preferences.sidebar_collapsed)
        self.sidebar_collapsed_checkbox.setToolTip(
            "This preference takes effect the next time Task Manager starts."
        )
        self.sidebar_collapsed_checkbox.setStyleSheet(self._checkbox_style())
        self.sidebar_collapsed_checkbox.toggled.connect(self._save_sidebar_collapsed)
        window_layout.addWidget(self.sidebar_collapsed_checkbox)
        content_layout.addWidget(window_card)

        shortcuts_card, shortcuts_layout = self._make_card("Keyboard Shortcuts", COLORS["cyan"])
        shortcut_form = QFormLayout()
        shortcut_form.setHorizontalSpacing(26)
        shortcut_form.setVerticalSpacing(9)
        shortcut_rows = (
            ("Ctrl+R", "Reload the current page"),
            ("Ctrl+F", "Focus this page’s search field (except Performance)"),
            ("Esc", "Clear the search box"),
            (
                "Ctrl+1 … Ctrl+8",
                "Open Processes, Performance, App history, Startup apps, Users, Details, Services, or Settings",
            ),
        )
        for keys, action in shortcut_rows:
            key_label = QLabel(keys)
            key_label.setStyleSheet(f"color: {COLORS['cyan']}; font-weight: 700;")
            action_label = QLabel(action)
            action_label.setWordWrap(True)
            shortcut_form.addRow(key_label, action_label)
        shortcuts_layout.addLayout(shortcut_form)
        content_layout.addWidget(shortcuts_card)
        self._settings_cards = [general_card, window_card, shortcuts_card]
        self.no_results_label = QLabel("No settings match your search.")
        self.no_results_label.setStyleSheet(f"color: {COLORS['muted']}; padding: 12px;")
        self.no_results_label.hide()
        content_layout.addWidget(self.no_results_label)
        content_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

    def set_search(self, text: str) -> None:
        query = text.strip().casefold()
        visible_cards = 0
        for card in self._settings_cards:
            searchable_text = [
                child.text() for child in card.findChildren(QLabel)
            ]
            searchable_text.extend(
                child.text() for child in card.findChildren(QCheckBox)
            )
            for combo in card.findChildren(QComboBox):
                searchable_text.extend(
                    combo.itemText(index) for index in range(combo.count())
                )
            matches = not query or any(
                query in value.casefold() for value in searchable_text
            )
            card.setVisible(matches)
            visible_cards += int(matches)
        self.no_results_label.setVisible(bool(query) and visible_cards == 0)

    def focus_search(self) -> None:
        self.page_actions.focus_search()

    def clear_search(self, hide: bool = False) -> None:
        self.page_actions.clear_search(hide=hide)

    def refresh(self) -> None:
        for widget, value in (
            (self.default_page_combo, self.preferences.default_page),
            (self.refresh_combo, self.preferences.refresh_interval_ms),
        ):
            previous = widget.blockSignals(True)
            index = widget.findData(value)
            if index >= 0:
                widget.setCurrentIndex(index)
            widget.blockSignals(previous)
        for widget, value in (
            (self.confirm_end_checkbox, self.preferences.confirm_end_process),
            (self.always_on_top_checkbox, self.preferences.always_on_top),
            (self.start_maximized_checkbox, self.preferences.start_maximized),
            (self.sidebar_collapsed_checkbox, self.preferences.sidebar_collapsed),
        ):
            previous = widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(previous)

    @staticmethod
    def _make_card(title: str, accent: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background: {COLORS['surface']}; border: 1px solid {COLORS['border']}; "
            f"border-radius: 10px; }}"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 17)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setStyleSheet(f"color: {accent}; font-size: 11pt; font-weight: 700; border: 0;")
        layout.addWidget(heading)
        return card, layout

    @staticmethod
    def _checkbox_style() -> str:
        return (
            f"QCheckBox {{ color: {COLORS['text']}; spacing: 9px; }} "
            f"QCheckBox::indicator {{ width: 17px; height: 17px; border-radius: 4px; "
            f"border: 1px solid {COLORS['muted']}; background: {COLORS['background']}; }} "
            f"QCheckBox::indicator:checked {{ background: {COLORS['cyan']}; "
            f"border-color: {COLORS['cyan']}; }}"
        )

    @staticmethod
    def _combo_style() -> str:
        return f"""
            QComboBox {{ color: {COLORS['text']}; background: {COLORS['surface_input']};
                border: 1px solid {COLORS['border']}; border-radius: 7px;
                padding: 7px 10px; min-width: 190px; }}
            QComboBox:hover {{ border-color: {COLORS['cyan']}; }}
            QComboBox QAbstractItemView {{ color: {COLORS['text']};
                background: {COLORS['surface']}; selection-background-color: {COLORS['selection']};
                border: 1px solid {COLORS['border']}; }}
        """

    def _save_default_page(self, index: int) -> None:
        page = self.default_page_combo.itemData(index)
        if not page:
            return
        self.preferences.set_default_page(str(page))
        self._saved()

    def _save_refresh_interval(self, index: int) -> None:
        interval = self.refresh_combo.itemData(index)
        if interval is None:
            return
        self.preferences.set_refresh_interval_ms(int(interval))
        self._saved()

    def _save_confirm_end(self, enabled: bool) -> None:
        self.preferences.set_confirm_end_process(enabled)
        self._saved()

    def _save_always_on_top(self, enabled: bool) -> None:
        self.preferences.set_always_on_top(enabled)
        self._saved()

    def _save_start_maximized(self, enabled: bool) -> None:
        self.preferences.set_start_maximized(enabled)
        self._saved()

    def _save_sidebar_collapsed(self, enabled: bool) -> None:
        self.preferences.set_sidebar_collapsed(enabled)
        self._saved()

    def _saved(self) -> None:
        self.preferences_changed.emit()
