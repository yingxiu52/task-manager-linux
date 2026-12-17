"""Main application window and page navigation."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .features.app_history.app_history_page import AppHistoryPage
from .ui.theme import COLORS
from .features.details.details_page import DetailsPage
from .features.app_history.history import AppHistoryStore
from .core.monitor import SystemMonitor
from .features.performance.performance_page import PerformancePage
from .core.preferences import AppPreferences
from .features.processes.processes_page import ProcessesPage
from .features.services.services_page import ServicesPage
from .features.settings.settings_page import SettingsPage
from .features.startup_apps.startup_apps_page import StartupAppsPage
from .features.startup_apps.startup_manager import StartupAppsManager
from .features.users.user_monitor import sample_users
from .features.users.users_page import UsersPage
from .ui.widgets import NavButton


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Task Manager")
        self.resize(1120, 720)
        self.setMinimumSize(820, 520)
        self.preferences = AppPreferences()
        self.monitor = SystemMonitor()
        self.history_store = AppHistoryStore()
        self.startup_manager = StartupAppsManager()
        self._build_ui()
        if self.preferences.sidebar_collapsed:
            self._toggle_sidebar()
        self._shortcuts: list[QShortcut] = []
        self._build_shortcuts()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_data)
        self.apply_preferences()
        self.refresh_data()
        self.show_page(self.preferences.default_page)

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self.pages = QStackedWidget()
        self.processes_page = ProcessesPage()
        self.performance_page = PerformancePage()
        self.app_history_page = AppHistoryPage(self.history_store)
        self.startup_apps_page = StartupAppsPage(self.startup_manager)
        self.users_page = UsersPage()
        self.details_page = DetailsPage()
        self.services_page = ServicesPage()
        self.settings_page = SettingsPage(self.preferences)
        self.pages.addWidget(self.processes_page)
        self.pages.addWidget(self.performance_page)
        self.pages.addWidget(self.app_history_page)
        self.pages.addWidget(self.startup_apps_page)
        self.pages.addWidget(self.users_page)
        self.pages.addWidget(self.details_page)
        self.pages.addWidget(self.services_page)
        self.pages.addWidget(self.settings_page)
        self.processes_page.refresh_requested.connect(self.refresh_data)
        self.processes_page.go_to_details_requested.connect(self._go_to_details)
        self.performance_page.refresh_requested.connect(self.refresh_data)
        self.app_history_page.refresh_requested.connect(self.refresh_data)
        self.users_page.refresh_requested.connect(self.refresh_data)
        self.details_page.refresh_requested.connect(self.refresh_data)
        self.details_page.go_to_service_requested.connect(self._go_to_service)
        self.settings_page.preferences_changed.connect(self.apply_preferences)

        content_layout.addWidget(self.pages, 1)
        layout.addWidget(content, 1)
        self.setCentralWidget(root)

        self.setStyleSheet(f"""
            QWidget#root {{ background: {COLORS['background']}; color: {COLORS['text']}; }}
            QWidget {{ color: {COLORS['text']}; }}
            QFrame#sidebar {{ background: {COLORS['sidebar']}; border-right: 1px solid {COLORS['border']}; }}
            QLabel#navGroup {{ color: {COLORS['muted']}; font-size: 9pt; font-weight: 600;
                padding: 7px 10px 3px; }}
            QPushButton#sidebarToggle {{ color: {COLORS['muted']}; background: transparent;
                border: 0; border-radius: 8px; padding: 4px; font-size: 16pt; }}
            QPushButton#sidebarToggle:hover {{ color: {COLORS['cyan']};
                background: {COLORS['surface_hover']}; }}
            QLineEdit#search {{ color: {COLORS['text']}; background: {COLORS['surface_input']};
                border: 1px solid {COLORS['border']};
                border-radius: 8px; padding: 8px 12px; selection-background-color: {COLORS['lavender']};
                selection-color: {COLORS['background']}; }}
            QLineEdit#search:focus {{ border: 1px solid {COLORS['cyan']}; }}
            QPushButton {{ color: {COLORS['text']}; background: transparent; border: 1px solid {COLORS['border']};
                border-radius: 7px; padding: 7px 10px; }}
            QPushButton:hover:!disabled {{ background: {COLORS['surface_hover']}; }}
            QPushButton:disabled {{ color: {COLORS['disabled']}; }}
            QTableWidget {{ background: {COLORS['background']}; alternate-background-color: {COLORS['table_alt']};
                border: 0; gridline-color: {COLORS['grid']}; selection-background-color: {COLORS['selection']};
                selection-color: {COLORS['text']}; outline: 0; }}
            QTableWidget::item {{ padding: 5px 8px; border-bottom: 1px solid {COLORS['grid']}; }}
            QTableWidget::item:selected {{ border-bottom: 1px solid {COLORS['border']}; }}
            QHeaderView::section {{ background: {COLORS['background']}; color: {COLORS['muted']};
                padding: 8px 9px; border: 0; border-right: 1px solid {COLORS['border']};
                border-bottom: 1px solid {COLORS['border']}; font-size: 9pt; }}
            QScrollBar:vertical {{ background: {COLORS['background']}; width: 10px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {COLORS['scrollbar']}; border-radius: 5px; min-height: 28px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QMenu {{ background: {COLORS['surface']}; border: 1px solid {COLORS['border']}; padding: 5px; }}
            QMenu::item:selected {{ background: {COLORS['selection']}; color: {COLORS['cyan']}; }}
        """)

    def _build_sidebar(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("sidebar")
        frame.setFixedWidth(204)
        sidebar = QVBoxLayout(frame)
        sidebar.setContentsMargins(8, 12, 8, 12)
        sidebar.setSpacing(5)
        self.sidebar_frame = frame
        self.sidebar_layout = sidebar
        self._sidebar_expanded = True
        self.nav_buttons = {}
        self._nav_group_labels = []

        self.sidebar_toggle_button = QPushButton("‹")
        self.sidebar_toggle_button.setObjectName("sidebarToggle")
        self.sidebar_toggle_button.setFixedSize(36, 36)
        self.sidebar_toggle_button.setAccessibleName("Collapse navigation sidebar")
        self.sidebar_toggle_button.setToolTip("Collapse sidebar")
        self.sidebar_toggle_button.clicked.connect(self._toggle_sidebar)
        sidebar.addWidget(
            self.sidebar_toggle_button,
            alignment=Qt.AlignmentFlag.AlignRight,
        )

        groups = (
            ("Monitoring", (
                ("▤", "Processes", "Processes"),
                ("◴", "Performance", "Performance"),
                ("↥", "Startup Apps", "Startup apps"),
                ("♙", "Users", "Users"),
            )),
            ("Details", (
                ("☷", "Details", "Details"),
                ("⚙", "Services", "Services"),
                ("◷", "App History", "App history"),
            )),
        )
        for group_index, (group_name, nav_items) in enumerate(groups):
            if group_index:
                sidebar.addSpacing(12)
            heading = QLabel(group_name)
            heading.setObjectName("navGroup")
            sidebar.addWidget(heading)
            self._nav_group_labels.append(heading)
            for glyph, label, page_name in nav_items:
                button = NavButton(glyph, label, COLORS["cyan"], expanded=True)
                button.clicked.connect(
                    lambda checked=False, page=page_name: self.show_page(page)
                )
                sidebar.addWidget(button)
                self.nav_buttons[page_name] = button

        sidebar.addStretch(1)
        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background: {COLORS['border']}; border: 0;")
        sidebar.addWidget(divider)
        sidebar.addSpacing(8)
        settings = NavButton("⚙", "Settings", COLORS["cyan"], expanded=True)
        settings.clicked.connect(lambda: self.show_page("Settings"))
        sidebar.addWidget(settings)
        self.nav_buttons["Settings"] = settings
        self.nav_buttons["Processes"].setChecked(True)
        return frame

    def _toggle_sidebar(self) -> None:
        self._sidebar_expanded = not self._sidebar_expanded
        expanded = self._sidebar_expanded
        self.sidebar_frame.setFixedWidth(204 if expanded else 58)
        self.sidebar_toggle_button.setText("‹" if expanded else "›")
        toggle_name = "Collapse" if expanded else "Expand"
        self.sidebar_toggle_button.setAccessibleName(f"{toggle_name} navigation sidebar")
        self.sidebar_toggle_button.setToolTip(f"{toggle_name} sidebar")
        self.sidebar_layout.setAlignment(
            self.sidebar_toggle_button,
            Qt.AlignmentFlag.AlignRight if expanded else Qt.AlignmentFlag.AlignHCenter,
        )
        for heading in self._nav_group_labels:
            heading.setVisible(expanded)
        for button in self.nav_buttons.values():
            button.set_navigation_expanded(expanded)
            self.sidebar_layout.setAlignment(
                button,
                Qt.AlignmentFlag(0) if expanded else Qt.AlignmentFlag.AlignHCenter,
            )

    def show_page(self, name: str) -> None:
        if name == "Processes":
            self.pages.setCurrentWidget(self.processes_page)
            self._activate_nav_button(name)
            return
        if name == "Performance":
            self.pages.setCurrentWidget(self.performance_page)
            self._activate_nav_button(name)
            return
        if name == "App history":
            self.pages.setCurrentWidget(self.app_history_page)
            self.app_history_page.update_data()
            self._activate_nav_button(name)
            return
        if name == "Startup apps":
            self.pages.setCurrentWidget(self.startup_apps_page)
            self.startup_apps_page.refresh()
            self._activate_nav_button(name)
            return
        if name == "Users":
            self.pages.setCurrentWidget(self.users_page)
            self._activate_nav_button(name)
            return
        if name == "Details":
            self.pages.setCurrentWidget(self.details_page)
            self._activate_nav_button(name)
            return
        if name == "Services":
            self.pages.setCurrentWidget(self.services_page)
            self.services_page.refresh()
            self._activate_nav_button(name)
            return
        if name == "Settings":
            self.pages.setCurrentWidget(self.settings_page)
            self._activate_nav_button(name)
            return

        QMessageBox.information(
            self,
            name,
            f"The {name} view is planned for a later development phase.",
        )
        current = self.pages.currentWidget()
        for page_name, button in self.nav_buttons.items():
            button.setChecked(
                (page_name == "Processes" and current is self.processes_page)
                or (page_name == "Performance" and current is self.performance_page)
                or (page_name == "App history" and current is self.app_history_page)
                or (page_name == "Startup apps" and current is self.startup_apps_page)
                or (page_name == "Users" and current is self.users_page)
                or (page_name == "Details" and current is self.details_page)
                or (page_name == "Services" and current is self.services_page)
                or (page_name == "Settings" and current is self.settings_page)
            )

    def _go_to_details(self, process_id: int) -> None:
        self.processes_page.clear_search()
        self.show_page("Details")
        if not self.details_page.select_process(process_id):
            self.refresh_data()
            if not self.details_page.select_process(process_id):
                QMessageBox.information(
                    self,
                    "Process details",
                    "That process is no longer in the live process list.",
                )

    def _go_to_service(self, service_name: str) -> None:
        self.show_page("Services")
        if not self.services_page.select_service(service_name):
            QMessageBox.information(
                self,
                "Go to service",
                f"The process belongs to {service_name}, but that unit is not in the system Services list.",
            )

    def _build_shortcuts(self) -> None:
        pages = (
            "Processes", "Performance", "App history", "Startup apps",
            "Users", "Details", "Services", "Settings",
        )
        for index, page in enumerate(pages, start=1):
            self._register_shortcut(f"Ctrl+{index}", lambda target=page: self.show_page(target))
        self._register_shortcut("Ctrl+R", self._reload_current_page)
        self._register_shortcut("Ctrl+F", self._focus_search)
        self._register_shortcut("Escape", self._clear_search)

    def _register_shortcut(self, sequence: str, callback) -> None:
        shortcut = QShortcut(QKeySequence(sequence), self)
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        shortcut.activated.connect(callback)
        self._shortcuts.append(shortcut)

    def _focus_search(self) -> None:
        page = self.pages.currentWidget()
        actions = getattr(page, "page_actions", None)
        if actions is not None:
            actions.focus_search()

    def _reload_current_page(self) -> None:
        page = self.pages.currentWidget()
        actions = getattr(page, "page_actions", None)
        if actions is not None:
            actions.reload_requested.emit()
        else:
            self.refresh_data()

    def _clear_search(self) -> None:
        page = self.pages.currentWidget()
        actions = getattr(page, "page_actions", None)
        if actions is not None:
            actions.clear_search(hide=True)

    def _activate_nav_button(self, active_name: str) -> None:
        for name, button in self.nav_buttons.items():
            button.setChecked(name == active_name)

    def refresh_data(self) -> None:
        system = self.monitor.sample_system()
        processes = self.monitor.sample_processes()
        self.processes_page.update_data(processes, system)
        self.performance_page.update_data(system)
        self.history_store.update(processes)
        if self.pages.currentWidget() is self.app_history_page:
            self.app_history_page.update_data()
        self.users_page.update_data(sample_users(processes))
        self.details_page.update_data(processes)

    def apply_preferences(self) -> None:
        desired_topmost = self.preferences.always_on_top
        current_topmost = bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        if desired_topmost != current_topmost:
            was_visible = self.isVisible()
            was_maximized = self.isMaximized()
            was_minimized = self.isMinimized()
            flags = self.windowFlags()
            flags = (
                flags | Qt.WindowType.WindowStaysOnTopHint
                if desired_topmost
                else flags & ~Qt.WindowType.WindowStaysOnTopHint
            )
            self.setWindowFlags(flags)
            if was_visible:
                if was_maximized:
                    self.showMaximized()
                elif was_minimized:
                    self.showMinimized()
                else:
                    self.show()
        if not self.isVisible():
            if self.preferences.start_maximized:
                self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
            else:
                self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMaximized)

        if hasattr(self, "timer"):
            interval = self.preferences.refresh_interval_ms
            if interval == 0:
                self.timer.stop()
            else:
                self.timer.start(interval)
        if hasattr(self, "details_page"):
            self.details_page.set_confirm_before_end(self.preferences.confirm_end_process)
        if hasattr(self, "processes_page"):
            self.processes_page.set_confirm_before_end(self.preferences.confirm_end_process)

    def closeEvent(self, event) -> None:
        self.app_history_page.flush()
        super().closeEvent(event)
