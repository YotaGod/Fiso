"""Modern dark-mode stylesheet for Fiso — Pemilah Foto Otomatis."""

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #121417;
    color: #E6E8EB;
    font-family: "Segoe UI", "Inter", "SF Pro Text", sans-serif;
    font-size: 13px;
}

QGroupBox {
    background-color: #1A1D22;
    border: 1px solid #2A2F38;
    border-radius: 10px;
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #8AB4F8;
}

QLineEdit, QComboBox {
    background-color: #22262E;
    border: 1px solid #343B46;
    border-radius: 6px;
    padding: 7px 10px;
    color: #E6E8EB;
}

QLineEdit:focus, QComboBox:focus {
    border: 1px solid #4C8BF5;
}

QPushButton {
    background-color: #262B34;
    border: 1px solid #383F4B;
    border-radius: 7px;
    padding: 8px 16px;
    color: #E6E8EB;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #303642;
}

QPushButton:pressed {
    background-color: #1E222A;
}

QPushButton#primaryButton {
    background-color: #3B82F6;
    border: none;
    color: #FFFFFF;
    font-weight: 600;
    padding: 10px 20px;
}

QPushButton#primaryButton:hover {
    background-color: #2563EB;
}

QPushButton#dangerButton {
    background-color: #DC2626;
    border: none;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#dangerButton:hover {
    background-color: #B91C1C;
}

QProgressBar {
    background-color: #22262E;
    border: 1px solid #343B46;
    border-radius: 8px;
    text-align: center;
    height: 22px;
    color: #FFFFFF;
    font-weight: 600;
}

QProgressBar::chunk {
    background-color: #3B82F6;
    border-radius: 7px;
}

QTabWidget::pane {
    border: 1px solid #2A2F38;
    border-radius: 8px;
    background-color: #16191E;
}

QTabBar::tab {
    background-color: #1E2229;
    color: #9AA4B2;
    padding: 9px 16px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: 500;
}

QTabBar::tab:selected {
    background-color: #3B82F6;
    color: #FFFFFF;
    font-weight: 600;
}

QScrollArea {
    border: none;
    background-color: transparent;
}

QCheckBox, QRadioButton {
    spacing: 8px;
}
"""
