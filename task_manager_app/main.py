"""Start the Ubuntu Task Manager application."""

import sys
from PySide6.QtWidgets import QApplication
from .main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Task Manager")
    app.setOrganizationName("Task Manager on Linux")
    window = MainWindow()
    window.show()
    return app.exec()
