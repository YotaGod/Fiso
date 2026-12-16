"""Uji layar pratinjau & setup: tab tidak terbaca, pintasan Lightbox, pindah kategori, dan QSettings."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from core.models import Category, FileActionMode, PhotoItem, ScanConfig, SharpnessPreset
from ui.preview_screen import DuplicateCompareDialog, PhotoDetailDialog, PreviewScreen
from ui.setup_screen import SetupScreen


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_tab_tidak_terbaca_tampil_walau_kategorinya_tidak_dipilih(app, tmp_path: Path) -> None:
    items = [
        PhotoItem(path=tmp_path / "rusak.jpg", category=Category.TIDAK_TERBACA, reason="rusak", excluded=True),
        PhotoItem(path=tmp_path / "ok.jpg", category=Category.CUKUP, reason="ok"),
    ]
    config = ScanConfig(
        source_dir=tmp_path,
        output_dir=tmp_path / "hasil",
        enabled_categories={Category.CUKUP},
        action_mode=FileActionMode.COPY,
    )
    screen = PreviewScreen()

    screen.load_results(items, config)

    labels = [screen.tab_bar.tabText(i) for i in range(screen.tab_bar.count())]
    assert any(label.startswith("Tidak Terbaca") for label in labels), labels
    assert any(label.startswith("Cukup") for label in labels), labels


def test_lightbox_keyboard_shortcuts_and_live_tab_counts(
    app, tmp_path: Path, make_image
) -> None:
    p1 = make_image(tmp_path / "a.jpg")
    p2 = make_image(tmp_path / "b.jpg")
    items = [
        PhotoItem(path=p1, category=Category.CUKUP, reason="awal"),
        PhotoItem(path=p2, category=Category.CUKUP, reason="kedua"),
    ]
    config = ScanConfig(
        source_dir=tmp_path,
        output_dir=tmp_path / "hasil",
        enabled_categories={Category.BAGUS, Category.CUKUP},
        action_mode=FileActionMode.COPY,
    )
    screen = PreviewScreen()
    screen.load_results(items, config)

    dlg = PhotoDetailDialog(
        model=screen.model,
        source_rows=[0, 1],
        current_pos=0,
        exclude_label="Jangan ikut disalin",
        on_item_changed=screen._refresh_tab_counts,
        parent=screen,
    )

    # Geser kanan ke item kedua (b.jpg), lalu tekan '1' untuk pindah ke Bagus, lalu 'X' untuk exclude
    dlg.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    assert dlg.item.path == p2

    dlg.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_1, Qt.KeyboardModifier.NoModifier))
    assert items[1].category is Category.BAGUS
    assert "Dipilih manual" in items[1].reason

    dlg.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_X, Qt.KeyboardModifier.NoModifier))
    assert items[1].excluded is True

    labels = [screen.tab_bar.tabText(i) for i in range(screen.tab_bar.count())]
    assert "Bagus (1)" in labels
    assert "Cukup (1)" in labels
    dlg.close()


def test_setup_screen_persists_preferences_via_qsettings(app, tmp_path: Path) -> None:
    ini_path = tmp_path / "prefs.ini"
    src_dir = tmp_path / "foto_kerja"
    src_dir.mkdir()

    s1 = QSettings(str(ini_path), QSettings.Format.IniFormat)
    w1 = SetupScreen(settings=s1)
    w1.source_edit.setText(str(src_dir))
    w1.move_radio.setChecked(True)
    w1.raw_sidecar_cb.setChecked(False)
    w1.group_by_date_cb.setChecked(True)
    w1.preset_combo.setCurrentIndex(1)  # Ketat
    w1._on_start_clicked()

    # Muat ulang layar baru dengan QSettings yang sama
    s2 = QSettings(str(ini_path), QSettings.Format.IniFormat)
    w2 = SetupScreen(settings=s2)
    assert w2.source_edit.text() == str(src_dir)
    assert w2.move_radio.isChecked() is True
    assert w2.raw_sidecar_cb.isChecked() is False
    assert w2.group_by_date_cb.isChecked() is True
    assert w2.preset_combo.currentData() == SharpnessPreset.KETAT


def test_duplicate_compare_swap_primary(app, tmp_path: Path, make_image) -> None:
    p_pri = make_image(tmp_path / "pri.jpg")
    p_dup1 = make_image(tmp_path / "dup1.jpg")
    p_dup2 = make_image(tmp_path / "dup2.jpg")

    items = [
        PhotoItem(path=p_pri, category=Category.BAGUS, reason="Tajam"),
        PhotoItem(
            path=p_dup1,
            category=Category.DUPLIKAT,
            reason="Foto kembar dari pri.jpg",
            duplicate_of=p_pri,
        ),
        PhotoItem(
            path=p_dup2,
            category=Category.DUPLIKAT,
            reason="Foto kembar dari pri.jpg",
            duplicate_of=p_pri,
        ),
    ]
    config = ScanConfig(
        source_dir=tmp_path,
        output_dir=tmp_path / "hasil",
        enabled_categories={Category.BAGUS, Category.DUPLIKAT},
        action_mode=FileActionMode.COPY,
    )
    screen = PreviewScreen()
    screen.load_results(items, config)

    cmp_dlg = DuplicateCompareDialog(
        model=screen.model,
        dup_row=1,
        exclude_label="Jangan ikut disalin",
        on_item_changed=screen._refresh_tab_counts,
        parent=screen,
    )
    cmp_dlg._on_swap()

    assert items[1].category is Category.BAGUS
    assert items[1].duplicate_of is None
    assert items[0].category is Category.DUPLIKAT
    assert items[0].duplicate_of == p_dup1
    assert items[2].duplicate_of == p_dup1
    cmp_dlg.close()


def test_on_organize_finished_menampilkan_pendamping_gagal(
    app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tugas 1: dialog akhir wajib menampilkan kegagalan RAW pendamping & peringatan tertinggal di sumber."""
    from PySide6.QtWidgets import QMessageBox

    screen = PreviewScreen()
    config = ScanConfig(
        source_dir=tmp_path,
        output_dir=tmp_path / "hasil",
        enabled_categories={Category.BAGUS},
        action_mode=FileActionMode.MOVE,
    )
    screen.load_results(
        [PhotoItem(path=tmp_path / "DSC0001.JPG", category=Category.BAGUS, reason="OK")],
        config,
    )

    journal = tmp_path / "hasil" / "undo_journal.20261216_090000.jsonl"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text('{"action": "Pindahkan"}\n', encoding="utf-8")

    captured: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox,
        "exec",
        lambda self: (captured.append((self.windowTitle(), self.text())), 0)[1],
    )

    screen._on_organize_finished(
        1,
        0,
        str(journal),
        False,
        0,
        {
            "companion_errors": 1,
            "companion_failed": [("DSC0001.ARW", "disk penuh")],
            "companion_left_in_source": ["DSC0001.ARW"],
            "missing_count": 0,
            "failed": [("DSC0001.ARW", "disk penuh")],
        },
    )

    assert len(captured) == 1
    _title, body = captured[0]
    assert "1 file pendamping gagal" in body.lower()
    assert "DSC0001.ARW" in body
    assert "disk penuh" in body
    assert "RAW tertinggal di folder sumber" in body
    assert "Undo" in body


def test_on_organize_finished_tanpa_journal_tidak_tampilkan_path_log(
    app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tugas 3: bila journal tidak ada di disk, tampilkan 'Tidak ada perubahan file.' bukan path fiktif."""
    from PySide6.QtWidgets import QMessageBox

    screen = PreviewScreen()
    config = ScanConfig(
        source_dir=tmp_path,
        output_dir=tmp_path / "hasil",
        enabled_categories={Category.BAGUS},
        action_mode=FileActionMode.COPY,
    )
    screen.load_results([], config)

    missing_journal = tmp_path / "hasil" / "undo_journal.jsonl"
    captured: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox,
        "exec",
        lambda self: (captured.append((self.windowTitle(), self.text())), 0)[1],
    )

    screen._on_organize_finished(
        0,
        0,
        str(missing_journal),
        False,
        0,
        {
            "companion_errors": 0,
            "missing_count": 2,
            "missing_files": ["a.jpg", "b.jpg"],
            "failed": [
                ("a.jpg", "file tidak ditemukan saat pemrosesan"),
                ("b.jpg", "file tidak ditemukan saat pemrosesan"),
            ],
        },
    )

    assert len(captured) == 1
    _title, body = captured[0]
    assert str(missing_journal) not in body
    assert "Log:" not in body
    assert "Tidak ada perubahan file." in body
    assert "2 file hilang" in body.lower()


def test_rekategorisasi_ke_kategori_nonaktif_diberi_peringatan(
    app, tmp_path: Path, make_image, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tugas 2: pindah kategori ke kategori yang tidak dicentang wajib memberi peringatan & opsi aktivasi."""
    from PySide6.QtCore import Qt as QtCore
    from PySide6.QtWidgets import QMessageBox

    p = make_image(tmp_path / "foto.jpg")
    items = [PhotoItem(path=p, category=Category.SANGAT_BURAM, reason="buram")]
    config = ScanConfig(
        source_dir=tmp_path,
        output_dir=tmp_path / "hasil",
        enabled_categories={Category.SANGAT_BURAM},
        action_mode=FileActionMode.COPY,
    )
    screen = PreviewScreen()
    screen.load_results(items, config)

    asked: list[tuple[str, str, object]] = []

    def fake_question(parent, title, text, buttons=None, default_btn=None):
        asked.append((title, text, default_btn))
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", fake_question)

    dlg = screen.create_detail_dialog([0], 0)
    dlg.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, QtCore.Key.Key_1, QtCore.KeyboardModifier.NoModifier))

    assert items[0].category is Category.BAGUS
    assert Category.BAGUS not in config.enabled_categories
    assert len(asked) == 1
    assert "Bagus" in asked[0][1]
    assert asked[0][2] == QMessageBox.StandardButton.No

    assert not dlg.inactive_warning_lbl.isHidden()
    assert "Kategori ini tidak dicentang di Pengaturan" in dlg.inactive_warning_lbl.text()
    assert "tidak akan disalin/dipindah" in dlg.inactive_warning_lbl.text()

    tooltip = screen.model.data(screen.model.index(0, 0), QtCore.ItemDataRole.ToolTipRole)
    assert "tidak dicentang" in tooltip.lower()
    dlg.close()


def test_branding_ui_menggunakan_nama_fiso(app, tmp_path: Path) -> None:
    from PySide6.QtWidgets import QLabel
    from ui.main_window import MainWindow

    win = MainWindow(app_dir=tmp_path)
    assert "Fiso" in win.windowTitle()
    assert win.setup_screen._settings.organizationName() == "Fiso"
    assert win.setup_screen._settings.applicationName() == "Fiso"
    label_texts = [lbl.text() for lbl in win.setup_screen.findChildren(QLabel)]
    assert any("Fiso" in text for text in label_texts)
    assert win.cache_dir.name == "thumb_cache"
    win.close()
