import sys

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from .gui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("폴더 비교")
    if sys.platform.startswith("win"):
        app.setFont(QFont("Malgun Gothic", 9))
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
