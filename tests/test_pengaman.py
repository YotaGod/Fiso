"""Uji pengaman operasi: default Salin dan isi dialog konfirmasi.

Konteks: aplikasi ini memindahkan/menyalin file. Kesalahan paling mahal adalah
foto tajam masuk folder Buram lalu ikut dihapus pengguna. Dua pengaman yang
diuji di sini tidak mengubah akurasi klasifikasi:
  1. default aksi = Salin, sehingga file asli tidak pernah hilang;
  2. dialog konfirmasi merinci jumlah per kategori dan memperingatkan bahwa
     kategori Buram berbatasan dengan Cukup.
"""

from __future__ import annotations

from pathlib import Path

from core.models import Category, FileActionMode, PhotoItem, ScanConfig
from ui.preview_screen import build_confirm_message


def _item(category: Category, name: str, excluded: bool = False) -> PhotoItem:
    return PhotoItem(
        path=Path(f"{name}.jpg"),
        category=category,
        reason="uji",
        excluded=excluded,
    )


def _config(mode: FileActionMode, enabled: set[Category] | None = None) -> ScanConfig:
    return ScanConfig(
        source_dir=Path("sumber"),
        output_dir=Path("hasil"),
        enabled_categories=set(Category) if enabled is None else enabled,
        action_mode=mode,
    )


def test_default_action_is_copy() -> None:
    """Tanpa memilih apa pun, aplikasi harus menyalin, bukan memindahkan."""
    config = ScanConfig(source_dir=Path("sumber"), output_dir=Path("hasil"))
    assert config.action_mode is FileActionMode.COPY


def test_konfirmasi_salin_menyebut_file_asli_tetap() -> None:
    items = [
        _item(Category.BAGUS, "a"),
        _item(Category.CUKUP, "b"),
        _item(Category.BURAM, "c"),
    ]
    pesan = build_confirm_message(items, _config(FileActionMode.COPY))

    assert "salin" in pesan.lower()
    assert "file asli tetap" in pesan.lower()
    assert "Bagus: 1" in pesan
    assert "Cukup: 1" in pesan
    assert "Buram (Blur): 1" in pesan


def test_konfirmasi_memperingatkan_buram_berbatasan() -> None:
    items = [_item(Category.BURAM, "c1"), _item(Category.BURAM, "c2")]
    pesan = build_confirm_message(items, _config(FileActionMode.COPY))

    assert "berbatasan dengan Cukup" in pesan
    assert "2 foto" in pesan


def test_konfirmasi_tanpa_buram_tidak_memperingatkan() -> None:
    items = [_item(Category.BAGUS, "a"), _item(Category.CUKUP, "b")]
    pesan = build_confirm_message(items, _config(FileActionMode.COPY))
    assert "berbatasan" not in pesan.lower()


def test_konfirmasi_mode_pindah_memperingatkan_undo() -> None:
    items = [_item(Category.CUKUP, "b")]
    pesan = build_confirm_message(items, _config(FileActionMode.MOVE))

    assert "pindahkan" in pesan.lower()
    assert "Undo" in pesan


def test_konfirmasi_menghitung_hanya_yang_aktif() -> None:
    items = [
        _item(Category.BAGUS, "aktif"),
        _item(Category.BAGUS, "dikecualikan", excluded=True),
        _item(Category.SCREENSHOT, "tidak-aktif"),
    ]
    config = _config(FileActionMode.COPY, enabled={Category.BAGUS})
    pesan = build_confirm_message(items, config)

    assert "Total: 1 foto" in pesan
    assert "Bagus: 1" in pesan
    assert "  Screenshot:" not in pesan
    assert "tidak akan diproses karena kategorinya tidak dicentang" in pesan.lower()


def test_konfirmasi_selalu_menyebut_folder_tujuan() -> None:
    items = [_item(Category.CUKUP, "b")]
    config = _config(FileActionMode.COPY)
    pesan = build_confirm_message(items, config)
    assert str(config.output_dir) in pesan


def test_estimasi_ukuran_hanya_menghitung_file_yang_akan_diproses(
    tmp_path: Path, make_image
) -> None:
    from ui.preview_screen import estimate_payload_bytes

    a = make_image(tmp_path / "a.jpg")
    b = make_image(tmp_path / "b.jpg")
    items = [
        _item(Category.CUKUP, "a"),
        _item(Category.CUKUP, "b", excluded=True),
    ]
    items[0].path = a
    items[1].path = b

    needed = estimate_payload_bytes(items, {Category.CUKUP})

    assert needed == a.stat().st_size


def test_peringatan_ruang_disk(tmp_path: Path) -> None:
    from ui.preview_screen import space_warning_message

    assert space_warning_message(1000, 2000, tmp_path) is None

    pesan = space_warning_message(1000, 500, tmp_path)

    assert pesan is not None
    assert "tidak cukup" in pesan.lower()


def test_konfirmasi_menyebut_file_tidak_terbaca() -> None:
    items = [
        _item(Category.CUKUP, "b"),
        _item(Category.TIDAK_TERBACA, "rusak", excluded=True),
    ]
    pesan = build_confirm_message(items, _config(FileActionMode.COPY))

    assert "1 file tidak terbaca" in pesan.lower()


def test_confirm_message_menyebut_kategori_tidak_aktif() -> None:
    """Tugas 2: item di kategori yang tidak dicentang harus disebut secara eksplisit."""
    items = [
        _item(Category.SANGAT_BURAM, "sb"),
        _item(Category.BAGUS, "b1"),
        _item(Category.BAGUS, "b2"),
        _item(Category.BAGUS, "b3"),
    ]
    config = _config(FileActionMode.COPY, enabled={Category.SANGAT_BURAM})
    pesan = build_confirm_message(items, config)

    assert "Tidak akan diproses karena kategorinya tidak dicentang: 3 foto (Bagus: 3)" in pesan
