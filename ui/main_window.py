"""Main application window coordinating the 3 screens."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths, QThreadPool
from PySide6.QtWidgets import QMainWindow, QMessageBox, QStackedWidget

from core.file_manager import count_raw_only_files
from core.models import PhotoItem, ScanConfig
from ui.preview_screen import PreviewScreen
from ui.progress_screen import ProgressScreen
from ui.setup_screen import SetupScreen
from ui.workers import ScanWorker


class MainWindow(QMainWindow):
    def __init__(self, app_dir: Path) -> None:
        super().__init__()
        self.app_dir = app_dir
        app_data = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
        self.cache_dir = (Path(app_data) if app_data else app_dir) / "thumb_cache"
        self.thread_pool = QThreadPool.globalInstance()
        self._current_worker: ScanWorker | None = None
        self._current_config: ScanConfig | None = None

        self.setWindowTitle("Fiso — Pemilah Foto Otomatis (Desktop 0-Token)")
        self.resize(1020, 720)

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        self.setup_screen = SetupScreen()
        self.progress_screen = ProgressScreen()
        self.preview_screen = PreviewScreen()

        self.stack.addWidget(self.setup_screen)
        self.stack.addWidget(self.progress_screen)
        self.stack.addWidget(self.preview_screen)

        self.setup_screen.start_scan_requested.connect(self._start_scan)
        self.progress_screen.cancel_requested.connect(self._cancel_scan)
        self.preview_screen.back_requested.connect(self._go_setup)
        self.preview_screen.completed.connect(self._go_setup)

    def _start_scan(self, config: ScanConfig) -> None:
        self._current_config = config
        self.progress_screen.reset()
        self.stack.setCurrentWidget(self.progress_screen)

        worker = ScanWorker(config, self.cache_dir)
        worker.signals.progress.connect(self.progress_screen.update_progress)
        worker.signals.finished.connect(self._on_scan_finished)
        worker.signals.error.connect(self._on_scan_error)
        self._current_worker = worker
        self.thread_pool.start(worker)

    def _cancel_scan(self) -> None:
        if self._current_worker is not None:
            self._current_worker.cancel()

    def _on_scan_finished(self, items: list[PhotoItem], was_cancelled: bool) -> None:
        self._current_worker = None
        if was_cancelled:
            QMessageBox.information(self, "Dibatalkan", "Pemeriksaan foto dibatalkan.")
            self._go_setup()
            return

        if not items:
            raw_only = 0
            if self._current_config is not None:
                raw_only = count_raw_only_files(
                    self._current_config.source_dir,
                    self._current_config.output_dir,
                )
            if raw_only > 0:
                QMessageBox.information(
                    self,
                    "Hanya Ditemukan File RAW",
                    f"Ditemukan {raw_only:,} file RAW kamera tanpa foto pratinjau (JPEG/HEIC/PNG/TIFF).\n\n"
                    "Aplikasi menganalisis gambar raster untuk kecepatan tinggi 100% offline. "
                    "Gunakan mode kamera RAW+JPEG atau ekspor JPEG pratinjau — file RAW & XMP "
                    "pendamping akan otomatis ikut terpilah bersama JPEG-nya.",
                )
            else:
                QMessageBox.information(
                    self,
                    "Tidak Ada Foto",
                    "Tidak ditemukan file foto yang didukung di folder tersebut.",
                )
            self._go_setup()
            return

        if self._current_config is not None:
            self.preview_screen.load_results(items, self._current_config)
            self.stack.setCurrentWidget(self.preview_screen)

    def _on_scan_error(self, message: str) -> None:
        self._current_worker = None
        QMessageBox.critical(self, "Terjadi Kesalahan", f"Gagal memeriksa foto:\n{message}")
        self._go_setup()

    def _go_setup(self) -> None:
        self.stack.setCurrentWidget(self.setup_screen)
