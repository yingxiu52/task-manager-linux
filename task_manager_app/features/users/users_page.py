"""Users page with account sessions and per-user process usage."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...ui.theme import COLORS, format_bytes, format_rate
from .user_monitor import UserSnapshot
from .user_sessions import LoginSession, SessionControlError, end_logind_session
from ...ui.widgets import PageActions


class UserTableItem(QTableWidgetItem):
    def __init__(self, text: str, sort_value: float | int | str) -> None:
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        left = self.data(Qt.ItemDataRole.UserRole)
        right = other.data(Qt.ItemDataRole.UserRole)
        try:
            return float(left) < float(right)
        except (TypeError, ValueError):
            return str(left).casefold() < str(right).casefold()


class UsersPage(QWidget):
    refresh_requested = Signal()
    COLUMNS = [
        "User", "Status", "CPU", "Memory (RSS)", "Disk", "Processes", "Sessions",
        "Terminal / Host",
    ]

    def __init__(self) -> None:
        super().__init__()
        self._search_text = ""
        self._users: list[UserSnapshot] = []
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
        title = QLabel("Users")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        bar.addWidget(title)
        bar.addStretch(1)
        self.end_session_button = QPushButton("Sign out session")
        self.end_session_button.setStyleSheet(f"color: {COLORS['red']};")
        self.end_session_button.setEnabled(False)
        self.end_session_button.setToolTip("Select another active session to sign it out")
        self.end_session_button.clicked.connect(self._show_session_menu)
        bar.addWidget(self.end_session_button)
        self.page_actions = PageActions(
            "Search users, sessions, or terminal", parent=toolbar,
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
        self.table.itemSelectionChanged.connect(self._update_action_buttons)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setMinimumHeight(44)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in range(1, 7):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        footer = QWidget()
        footer.setStyleSheet(
            f"background: {COLORS['surface']}; border-top: 1px solid {COLORS['border']};"
        )
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(18, 7, 18, 7)
        self.count_label = QLabel("Reading user sessions…")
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

    def update_data(self, users: list[UserSnapshot]) -> None:
        selected_username = self._selected_username()
        self._users = users
        sorting = self.table.isSortingEnabled()
        sort_column = self.table.horizontalHeader().sortIndicatorSection()
        sort_order = self.table.horizontalHeader().sortIndicatorOrder()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        for user in users:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values: list[tuple[str, float | int | str]] = [
                (user.username, user.username.casefold()),
                (user.status, user.status.casefold()),
                (f"{user.cpu_percent:.1f}%", user.cpu_percent),
                (format_bytes(user.memory_bytes), user.memory_bytes),
                (format_rate(user.disk_rate) if user.disk_rate is not None else "—",
                 user.disk_rate if user.disk_rate is not None else -1),
                (str(user.process_count), user.process_count),
                (str(user.session_count) if user.session_count else "—", user.session_count),
                (user.session_text, user.session_text.casefold()),
            ]
            for column, (text, sort_value) in enumerate(values):
                item = UserTableItem(text, sort_value)
                item.setData(Qt.ItemDataRole.UserRole + 1, user.username)
                if column in {2, 3, 4, 5, 6}:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if column == 1:
                    color = COLORS["mint"] if user.is_current_user else COLORS["cyan"]
                    item.setForeground(QColor(color))
                if column == 7 and not user.session_count:
                    item.setToolTip("No terminal or host details were reported for this account.")
                self.table.setItem(row, column, item)

        self.table.setSortingEnabled(sorting)
        if sorting and sort_column >= 0:
            self.table.sortItems(sort_column, sort_order)
        if selected_username:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item and item.data(Qt.ItemDataRole.UserRole + 1) == selected_username:
                    self.table.setCurrentCell(row, 0)
                    break
        self._apply_filter()

    def _selected_username(self) -> str | None:
        row = self.table.currentRow()
        if row < 0 or self.table.isRowHidden(row):
            return None
        item = self.table.item(row, 0) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole + 1) if item else None

    def _selected_user(self) -> UserSnapshot | None:
        username = self._selected_username()
        return next((user for user in self._users if user.username == username), None)

    def _update_action_buttons(self) -> None:
        user = self._selected_user()
        eligible = [session for session in user.login_sessions if not session.is_current] if user else []
        self.end_session_button.setEnabled(bool(eligible))
        if user and user.login_sessions and not eligible:
            self.end_session_button.setToolTip("The current desktop session is protected")
        else:
            self.end_session_button.setToolTip("Select another active session to sign it out")

    def _show_session_menu(self) -> None:
        user = self._selected_user()
        if user is None:
            return
        sessions = [session for session in user.login_sessions if not session.is_current]
        if not sessions:
            QMessageBox.information(
                self,
                "Sign out session",
                "There are no other controllable sessions for this account. "
                "The current desktop session is protected.",
            )
            return

        menu = QMenu(self)
        for session in sessions:
            action = menu.addAction(session.label)
            action.triggered.connect(
                lambda checked=False, selected=session, owner=user.username:
                self._confirm_end_session(owner, selected)
            )
        menu.exec(self.end_session_button.mapToGlobal(self.end_session_button.rect().bottomLeft()))

    def _confirm_end_session(self, username: str, session: LoginSession) -> None:
        answer = QMessageBox.warning(
            self,
            "Sign out session",
            f"Sign out {username} from {session.label}?\n\n"
            "Programs in that session will be closed and unsaved work may be lost.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            end_logind_session(session.session_id, username)
        except SessionControlError as error:
            QMessageBox.warning(self, "Could not sign out session", str(error))
            self.refresh_requested.emit()
            return
        self.count_label.setText(f"Signed out {username} · {session.label}")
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

        process_count = sum(user.process_count for user in self._users)
        if self._search_text:
            self.count_label.setText(f"{visible} matching users · {len(self._users)} total")
        elif self._users:
            account_label = "account" if len(self._users) == 1 else "accounts"
            self.count_label.setText(
                f"{len(self._users)} signed-in {account_label} · {process_count} visible processes"
            )
        else:
            self.count_label.setText("No signed-in user sessions found")
        self._update_action_buttons()
