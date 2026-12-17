"""Persistent, validated user preferences for the Task Manager."""

from PySide6.QtCore import QSettings

from ..ui.theme import REFRESH_INTERVAL_MS


class AppPreferences:
    DEFAULT_PAGES = (
        "Processes",
        "Performance",
        "App history",
        "Startup apps",
        "Users",
        "Details",
        "Services",
    )
    REFRESH_INTERVALS_MS = (0, 750, 1500, 3000)

    def __init__(self) -> None:
        self._settings = QSettings()

    @property
    def default_page(self) -> str:
        value = str(self._settings.value("general/default_page", "Processes"))
        return value if value in self.DEFAULT_PAGES else "Processes"

    @property
    def refresh_interval_ms(self) -> int:
        try:
            value = int(self._settings.value("general/refresh_interval_ms", REFRESH_INTERVAL_MS))
        except (TypeError, ValueError):
            return REFRESH_INTERVAL_MS
        return value if value in self.REFRESH_INTERVALS_MS else REFRESH_INTERVAL_MS

    @property
    def confirm_end_process(self) -> bool:
        value = self._settings.value("processes/confirm_end_process", True)
        if isinstance(value, bool):
            return value
        return str(value).casefold() not in {"0", "false", "no", "off", ""}

    @property
    def always_on_top(self) -> bool:
        return self._read_bool("window/always_on_top", False)

    @property
    def start_maximized(self) -> bool:
        return self._read_bool("window/start_maximized", False)

    @property
    def sidebar_collapsed(self) -> bool:
        return self._read_bool("window/sidebar_collapsed", False)

    def set_default_page(self, page: str) -> None:
        self._settings.setValue(
            "general/default_page",
            page if page in self.DEFAULT_PAGES else "Processes",
        )
        self._settings.sync()

    def set_refresh_interval_ms(self, interval_ms: int) -> None:
        value = interval_ms if interval_ms in self.REFRESH_INTERVALS_MS else REFRESH_INTERVAL_MS
        self._settings.setValue("general/refresh_interval_ms", value)
        self._settings.sync()

    def set_confirm_end_process(self, enabled: bool) -> None:
        self._settings.setValue("processes/confirm_end_process", bool(enabled))
        self._settings.sync()

    def set_always_on_top(self, enabled: bool) -> None:
        self._settings.setValue("window/always_on_top", bool(enabled))
        self._settings.sync()

    def set_start_maximized(self, enabled: bool) -> None:
        self._settings.setValue("window/start_maximized", bool(enabled))
        self._settings.sync()

    def set_sidebar_collapsed(self, enabled: bool) -> None:
        self._settings.setValue("window/sidebar_collapsed", bool(enabled))
        self._settings.sync()

    def _read_bool(self, key: str, default: bool) -> bool:
        value = self._settings.value(key, default)
        if isinstance(value, bool):
            return value
        text = str(value).strip().casefold()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off", ""}:
            return False
        return default
