"""Screen 1: Pilih Folder (Setup)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from core.file_manager import undo_last_operation
from core.models import (
    Category,
    FileActionMode,
    ScanConfig,
    SharpnessPreset,
)


class SetupScreen(QWidget):
    start_scan_requested = Signal(ScanConfig)

    def __init__(
        self,
        parent: QWidget | None = None,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings or QSettings("Fiso", "Fiso")
        self._output_customized = False
        self.setAcceptDrops(True)
        self._build_ui()
        self._load_settings()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        title = QLabel("Fiso — Pemilah Foto Otomatis")
        title.setStyleSheet("font-size: 22px; font-weight: 700; color: #FFFFFF;")
        subtitle = QLabel(
            "Rapikan ribuan foto secara otomatis dan 100% offline langsung di komputer Anda."
        )
        subtitle.setStyleSheet("color: #9AA4B2; margin-bottom: 4px;")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # 1. Folder Selection
        folder_group = QGroupBox("Pilih Lokasi Folder")
        folder_layout = QVBoxLayout(folder_group)
        folder_layout.setSpacing(10)

        src_row = QHBoxLayout()
        src_lbl = QLabel("Folder Foto:")
        src_lbl.setFixedWidth(95)
        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("Pilih atau seret folder yang berisi foto-foto Anda ke sini...")
        self.source_edit.textChanged.connect(self._on_source_changed)
        src_btn = QPushButton("Pilih...")
        src_btn.clicked.connect(self._browse_source)
        src_row.addWidget(src_lbl)
        src_row.addWidget(self.source_edit, 1)
        src_row.addWidget(src_btn)
        folder_layout.addLayout(src_row)

        dst_row = QHBoxLayout()
        dst_lbl = QLabel("Folder Hasil:")
        dst_lbl.setFixedWidth(95)
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("Otomatis sama dengan Folder Foto")
        self.output_edit.textEdited.connect(self._on_output_edited)
        dst_btn = QPushButton("Pilih...")
        dst_btn.clicked.connect(self._browse_output)
        dst_row.addWidget(dst_lbl)
        dst_row.addWidget(self.output_edit, 1)
        dst_row.addWidget(dst_btn)
        folder_layout.addLayout(dst_row)

        layout.addWidget(folder_group)

        # 2. Categories
        cat_group = QGroupBox("Kategori yang Ingin Dipisahkan")
        cat_layout = QGridLayout(cat_group)
        self.category_checks: dict[Category, QCheckBox] = {}
        for idx, cat in enumerate(Category):
            cb = QCheckBox(cat.value)
            cb.setChecked(cat != Category.TIDAK_TERBACA)
            self.category_checks[cat] = cb
            cat_layout.addWidget(cb, idx // 4, idx % 4)
        layout.addWidget(cat_group)

        # 3. Collapsible Advanced Settings
        self.adv_toggle_btn = QPushButton("▸ Pengaturan Lanjutan")
        self.adv_toggle_btn.setCheckable(True)
        self.adv_toggle_btn.setChecked(False)
        self.adv_toggle_btn.setStyleSheet(
            "QPushButton { text-align: left; background: transparent; border: none; color: #8AB4F8; font-weight: 600; padding: 4px 0; }"
        )
        self.adv_toggle_btn.toggled.connect(self._toggle_advanced)
        layout.addWidget(self.adv_toggle_btn)

        self.adv_panel = QGroupBox()
        self.adv_panel.setVisible(False)
        adv_layout = QVBoxLayout(self.adv_panel)
        adv_layout.setSpacing(12)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Tingkat Sensitivitas Blur:"))
        self.preset_combo = QComboBox()
        for preset in SharpnessPreset:
            self.preset_combo.addItem(preset.value, preset)
        self.preset_combo.setCurrentIndex(0)  # Standar
        preset_row.addWidget(self.preset_combo, 1)
        adv_layout.addLayout(preset_row)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Cara Merapikan File:"))
        self.move_radio = QRadioButton("Pindahkan ke subfolder")
        self.copy_radio = QRadioButton("Salin ke subfolder")
        self.copy_radio.setChecked(True)
        self.copy_radio.setToolTip(
            "Disarankan saat pemakaian pertama: file asli tetap ada, jadi kesalahan klasifikasi tidak menghilangkan foto."
        )
        mode_row.addWidget(self.move_radio)
        mode_row.addWidget(self.copy_radio)
        mode_row.addStretch(1)
        adv_layout.addLayout(mode_row)

        self.raw_sidecar_cb = QCheckBox(
            "Ikut sertakan file RAW & XMP pendamping (untuk pemotretan RAW+JPEG)"
        )
        self.raw_sidecar_cb.setChecked(True)
        self.raw_sidecar_cb.setToolTip(
            "Jika aktif, file .CR2/.CR3/.NEF/.ARW/.RAF/.DNG/.XMP dengan nama sama akan ikut disalin/dipindah bersama foto JPEG-nya."
        )
        adv_layout.addWidget(self.raw_sidecar_cb)

        self.group_by_date_cb = QCheckBox(
            "Kelompokkan per tanggal pemotretan (Kategori/YYYY-MM-DD/)"
        )
        self.group_by_date_cb.setChecked(False)
        self.group_by_date_cb.setToolTip(
            "Membuat subfolder tanggal berdasarkan EXIF DateTimeOriginal di dalam setiap folder kategori."
        )
        adv_layout.addWidget(self.group_by_date_cb)

        undo_row = QHBoxLayout()
        self.undo_btn = QPushButton("Batalkan Perubahan Terakhir (Undo)")
        self.undo_btn.clicked.connect(self._handle_undo)
        undo_row.addWidget(self.undo_btn)
        undo_row.addStretch(1)
        adv_layout.addLayout(undo_row)

        layout.addWidget(self.adv_panel)
        layout.addStretch(1)

        # Primary Action
        bottom_row = QHBoxLayout()
        bottom_row.addStretch(1)
        self.start_btn = QPushButton("Mulai Periksa Foto")
        self.start_btn.setObjectName("primaryButton")
        self.start_btn.clicked.connect(self._on_start_clicked)
        bottom_row.addWidget(self.start_btn)
        layout.addLayout(bottom_row)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).is_dir():
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile():
                folder = Path(url.toLocalFile())
                if folder.is_dir():
                    self.source_edit.setText(str(folder))
                    event.acceptProposedAction()
                    return
        event.ignore()

    def _load_settings(self) -> None:
        src = str(self._settings.value("source_dir", "") or "").strip()
        dst = str(self._settings.value("output_dir", "") or "").strip()
        if src:
            self.source_edit.setText(src)
        if dst and dst != src:
            self._output_customized = True
            self.output_edit.setText(dst)

        preset_val = str(self._settings.value("sharpness_preset", "") or "")
        for i in range(self.preset_combo.count()):
            data = self.preset_combo.itemData(i)
            if str(data) == preset_val:
                self.preset_combo.setCurrentIndex(i)
                break

        mode_val = str(self._settings.value("action_mode", FileActionMode.COPY.value) or "")
        if mode_val == FileActionMode.MOVE.value:
            self.move_radio.setChecked(True)
        else:
            self.copy_radio.setChecked(True)

        raw_val = self._settings.value("include_raw_sidecars", True)
        include_raw = str(raw_val).lower() not in ("false", "0", "no")
        self.raw_sidecar_cb.setChecked(include_raw)

        date_val = self._settings.value("group_by_date", False)
        group_by_date = str(date_val).lower() in ("true", "1", "yes")
        self.group_by_date_cb.setChecked(group_by_date)

        saved_cats = self._settings.value("enabled_categories", None)
        if isinstance(saved_cats, (list, tuple)):
            enabled_names = set(saved_cats)
            for cat, cb in self.category_checks.items():
                cb.setChecked(cat.value in enabled_names)

    def _save_settings(self, config: ScanConfig) -> None:
        self._settings.setValue("source_dir", str(config.source_dir))
        self._settings.setValue(
            "output_dir",
            str(config.output_dir) if self._output_customized else "",
        )
        self._settings.setValue("sharpness_preset", config.sharpness_preset.value)
        self._settings.setValue("action_mode", config.action_mode.value)
        self._settings.setValue("include_raw_sidecars", config.include_raw_sidecars)
        self._settings.setValue("group_by_date", config.group_by_date)
        self._settings.setValue(
            "enabled_categories", [cat.value for cat in config.enabled_categories]
        )
        self._settings.sync()

    def _toggle_advanced(self, checked: bool) -> None:
        self.adv_panel.setVisible(checked)
        self.adv_toggle_btn.setText("▾ Pengaturan Lanjutan" if checked else "▸ Pengaturan Lanjutan")

    def _browse_source(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Pilih Folder Foto")
        if folder:
            self.source_edit.setText(folder)

    def _browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Pilih Folder Hasil")
        if folder:
            self._output_customized = True
            self.output_edit.setText(folder)

    def _on_source_changed(self, text: str) -> None:
        if not self._output_customized:
            self.output_edit.setText(text)

    def _on_output_edited(self, text: str) -> None:
        self._output_customized = bool(text.strip())

    def _handle_undo(self) -> None:
        out_text = self.output_edit.text().strip() or self.source_edit.text().strip()
        if not out_text:
            QMessageBox.warning(self, "Folder Belum Dipilih", "Pilih Folder Hasil terlebih dahulu untuk membatalkan perubahan.")
            return
        ok, msg = undo_last_operation(Path(out_text))
        if ok:
            QMessageBox.information(self, "Berhasil", msg)
        else:
            QMessageBox.warning(self, "Tidak Dapat Membatalkan", msg)

    def _on_start_clicked(self) -> None:
        src_text = self.source_edit.text().strip()
        if not src_text:
            QMessageBox.warning(self, "Folder Kosong", "Silakan pilih Folder Foto terlebih dahulu.")
            return

        src_path = Path(src_text)
        if not src_path.exists() or not src_path.is_dir():
            QMessageBox.warning(self, "Folder Tidak Ditemukan", "Pastikan Folder Foto yang dipilih masih ada.")
            return

        out_text = self.output_edit.text().strip() or src_text
        out_path = Path(out_text)

        enabled = {cat for cat, cb in self.category_checks.items() if cb.isChecked()}
        if not enabled:
            QMessageBox.warning(self, "Kategori Kosong", "Pilih minimal satu kategori.")
            return

        preset_raw = self.preset_combo.currentData()
        preset = (
            preset_raw
            if isinstance(preset_raw, SharpnessPreset)
            else SharpnessPreset(str(preset_raw))
        )
        mode = FileActionMode.MOVE if self.move_radio.isChecked() else FileActionMode.COPY

        config = ScanConfig(
            source_dir=src_path,
            output_dir=out_path,
            enabled_categories=enabled,
            sharpness_preset=preset,
            action_mode=mode,
            include_raw_sidecars=self.raw_sidecar_cb.isChecked(),
            group_by_date=self.group_by_date_cb.isChecked(),
        )
        self._save_settings(config)
        self.start_scan_requested.emit(config)
