"""Screen 2: Real-time Scanning Progress."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ProgressScreen(QWidget):
    cancel_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(16)
        layout.addStretch(1)

        self.title_label = QLabel("Sedang Memeriksa Foto...")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setStyleSheet("font-size: 20px; font-weight: 700; color: #FFFFFF;")
        layout.addWidget(self.title_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.count_label = QLabel("0 / 0 foto dipindai")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_label.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(self.count_label)

        self.eta_label = QLabel("Estimasi waktu tersisa: menghitung...")
        self.eta_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.eta_label.setStyleSheet("color: #9AA4B2;")
        layout.addWidget(self.eta_label)

        self.file_label = QLabel("Menyiapkan...")
        self.file_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.file_label.setStyleSheet("color: #8AB4F8; font-size: 12px;")
        layout.addWidget(self.file_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton("Batalkan")
        self.cancel_btn.setObjectName("dangerButton")
        self.cancel_btn.clicked.connect(self._on_cancel)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        layout.addStretch(1)

    def reset(self) -> None:
        self.progress_bar.setValue(0)
        self.count_label.setText("Memeriksa 0 dari 0 foto...")
        self.eta_label.setText("Estimasi waktu tersisa: menghitung...")
        self.file_label.setText("Menemukan file gambar...")
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText("Batalkan")

    def update_progress(self, current: int, total: int, filename: str, eta_sec: float) -> None:
        pct = int((current / total) * 100) if total > 0 else 0
        self.progress_bar.setValue(pct)
        self.count_label.setText(f"Memeriksa {current:,} dari {total:,} foto ({pct}%)")

        if eta_sec >= 60:
            mins = int(eta_sec // 60)
            secs = int(eta_sec % 60)
            self.eta_label.setText(f"Estimasi waktu tersisa: {mins}m {secs}d")
        else:
            self.eta_label.setText(f"Estimasi waktu tersisa: {int(eta_sec)} detik")

        self.file_label.setText(f"Memproses: {filename}")

    def _on_cancel(self) -> None:
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("Membatalkan...")
        self.cancel_requested.emit()
