"""Shared application settings and formatting helpers."""

COLORS = {
    "background": "#11141c",
    "sidebar": "#171b25",
    "surface": "#1c212d",
    "surface_input": "#242b3a",
    "surface_hover": "#2b3344",
    "border": "#394356",
    "text": "#eaf0ff",
    "muted": "#bcc9e4",
    "disabled": "#8793aa",
    "cyan": "#a6ecff",
    "lavender": "#d1bdff",
    "pink": "#f2bce2",
    "mint": "#b1efd4",
    "lime": "#dff2b2",
    "amber": "#ffe0a8",
    "red": "#ffb5c0",
    "selection": "#30384c",
    "table_alt": "#161b25",
    "table_group": "#222938",
    "grid": "#2b3342",
    "scrollbar": "#4b566d",
}

REFRESH_INTERVAL_MS = 1500
HISTORY_SIZE = 60


def format_bytes(value: float) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def format_rate(value: float) -> str:
    return f"{format_bytes(max(value, 0))}/s"
