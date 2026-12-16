"""Entry point for Fiso — Pemilah Foto Otomatis (Desktop 0-Token)."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui.theme import DARK_STYLESHEET


def get_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_icon_path() -> Path | None:
    """Cari path assets/app.ico baik saat dijalankan dari source maupun PyInstaller."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "app.ico")
    candidates.append(get_app_dir() / "assets" / "app.ico")
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Fiso")
    app.setApplicationDisplayName("Fiso")
    app.setStyleSheet(DARK_STYLESHEET)

    window = MainWindow(app_dir=get_app_dir())
    icon_path = get_icon_path()
    if icon_path is not None:
        icon = QIcon(str(icon_path))
        app.setWindowIcon(icon)
        window.setWindowIcon(icon)

    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
