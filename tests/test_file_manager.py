"""Unit tests for file_manager: crash-safe journal, transactional undo, and output_dir exclusion."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from core.file_manager import (
    apply_organization,
    attach_companion_files,
    count_raw_only_files,
    discover_images,
    undo_last_operation,
)
from core.models import Category, FileActionMode, PhotoItem


def test_journal_written_before_move_and_crash_undo(
    tmp_path: Path, make_image, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    items = [
        PhotoItem(
            path=make_image(src_dir / f"foto_{i}.jpg"),
            category=Category.BAGUS,
            reason="OK",
        )
        for i in range(5)
    ]

    real_move = shutil.move
    call_count = 0

    def flaky_move(src: str, dst: str) -> str:
        nonlocal call_count
        call_count += 1
        if call_count == 3:
            raise OSError("Simulated crash on 3rd file")
        return real_move(src, dst)

    monkeypatch.setattr(shutil, "move", flaky_move)

    apply_organization(items, out_dir, FileActionMode.MOVE, {Category.BAGUS})

    journals = list(out_dir.glob("undo_journal.*.jsonl"))
    assert len(journals) == 1
    journal = journals[0]
    lines = [ln for ln in journal.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 5  # journal written before move for each attempted item

    monkeypatch.setattr(shutil, "move", real_move)
    ok, _ = undo_last_operation(out_dir)
    assert ok is True
    for i in range(5):
        assert (src_dir / f"foto_{i}.jpg").exists()


def test_undo_does_not_overwrite_existing_source(tmp_path: Path, make_image) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    p = make_image(src_dir / "dup_name.jpg")
    item = PhotoItem(path=p, category=Category.BAGUS, reason="OK")

    apply_organization([item], out_dir, FileActionMode.MOVE, {Category.BAGUS})
    # Recreate a new file with the same name in source
    make_image(src_dir / "dup_name.jpg")

    ok, _ = undo_last_operation(out_dir)
    assert ok is True
    assert (src_dir / "dup_name.jpg").exists()
    assert (src_dir / "dup_name_1.jpg").exists()


def test_discover_images_excludes_output_dir_inside_source(tmp_path: Path, make_image) -> None:
    src_dir = tmp_path / "fotos"
    out_dir = src_dir / "Hasil"
    make_image(src_dir / "a.jpg")
    make_image(out_dir / "Bagus" / "b.jpg")

    found = discover_images(src_dir, output_dir=out_dir)
    names = [p.name for p in found]
    assert "a.jpg" in names
    assert "b.jpg" not in names


def test_apply_organization_cancel_and_undo(tmp_path: Path, make_image) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    items = [
        PhotoItem(
            path=make_image(src_dir / f"foto_{i:02d}.jpg"),
            category=Category.BAGUS,
            reason="OK",
        )
        for i in range(20)
    ]

    moved_seen = 0

    def cancel_after_five() -> bool:
        return moved_seen >= 5

    def on_progress(done: int, total: int, name: str) -> None:
        nonlocal moved_seen
        moved_seen = done

    status: dict[str, object] = {}
    success, errors, log_path = apply_organization(
        items,
        out_dir,
        FileActionMode.MOVE,
        {Category.BAGUS},
        progress_cb=on_progress,
        should_cancel=cancel_after_five,
        status_out=status,
    )

    assert success == 5
    assert errors == 0
    assert status["cancelled"] is True
    assert status["remaining"] == 15
    lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 5

    ok, _ = undo_last_operation(out_dir)
    assert ok is True
    for i in range(20):
        assert (src_dir / f"foto_{i:02d}.jpg").exists()


def test_copy_keeps_original_and_undo_removes_copy(
    tmp_path: Path, make_image
) -> None:
    """Default aplikasi sekarang Salin: undo harus menghapus salinan, bukan aslinya."""
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    original = make_image(src_dir / "foto_asli.jpg")
    items = [PhotoItem(path=original, category=Category.BAGUS, reason="OK")]

    apply_organization(items, out_dir, FileActionMode.COPY, {Category.BAGUS})
    copied = out_dir / "Bagus" / "foto_asli.jpg"
    assert copied.exists()
    assert original.exists()
    assert original.read_bytes() == copied.read_bytes()

    ok, _ = undo_last_operation(out_dir)
    assert ok is True
    assert not copied.exists()
    assert original.exists()


def test_multi_session_undo(tmp_path: Path, make_image) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"

    run1_items = [
        PhotoItem(path=make_image(src_dir / f"r1_{i}.jpg"), category=Category.BAGUS, reason="OK")
        for i in range(3)
    ]
    run2_items = [
        PhotoItem(path=make_image(src_dir / f"r2_{i}.jpg"), category=Category.BAGUS, reason="OK")
        for i in range(3)
    ]

    apply_organization(run1_items, out_dir, FileActionMode.MOVE, {Category.BAGUS})
    apply_organization(run2_items, out_dir, FileActionMode.MOVE, {Category.BAGUS})

    # Undo 1: hanya mengembalikan 3 file run 2; run 1 masih di folder hasil
    ok1, _ = undo_last_operation(out_dir)
    assert ok1 is True
    for i in range(3):
        assert (src_dir / f"r2_{i}.jpg").exists()
        assert (out_dir / "Bagus" / f"r1_{i}.jpg").exists()

    # Undo 2: mengembalikan 3 file run 1
    ok2, _ = undo_last_operation(out_dir)
    assert ok2 is True
    for i in range(3):
        assert (src_dir / f"r1_{i}.jpg").exists()

    # Undo 3: tidak ada journal tersisa
    ok3, msg3 = undo_last_operation(out_dir)
    assert ok3 is False
    assert "tidak ditemukan" in msg3.lower()


def test_folder_album_bernama_bagus_tetap_dipindai(tmp_path: Path, make_image) -> None:
    """Kalau folder hasil di luar sumber, album bernama "Bagus" bukan hasil aplikasi."""
    src_dir = tmp_path / "lib"
    out_dir = tmp_path / "hasil_luar"
    make_image(src_dir / "Bagus" / "album.jpg")
    make_image(src_dir / "biasa.jpg")

    found = [p.name for p in discover_images(src_dir, out_dir)]

    assert found == ["album.jpg", "biasa.jpg"]


def test_folder_kategori_di_sumber_tetap_dilewati_saat_hasil_di_sumber(
    tmp_path: Path, make_image
) -> None:
    src_dir = tmp_path / "lib"
    make_image(src_dir / "Bagus" / "hasil_lama.jpg")
    make_image(src_dir / "biasa.jpg")

    found = [p.name for p in discover_images(src_dir, src_dir)]

    assert found == ["biasa.jpg"]


def test_run_tanpa_target_tidak_menutupi_undo_sebelumnya(
    tmp_path: Path, make_image
) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    original = make_image(src_dir / "a.jpg")
    item = PhotoItem(path=original, category=Category.BAGUS, reason="OK")

    apply_organization([item], out_dir, FileActionMode.MOVE, {Category.BAGUS})
    assert not original.exists()

    # Run kedua tidak punya target (semua dikecualikan): tidak boleh membuat
    # journal kosong yang menutupi journal run pertama.
    apply_organization(
        [PhotoItem(path=original, category=Category.BAGUS, reason="OK", excluded=True)],
        out_dir,
        FileActionMode.MOVE,
        {Category.BAGUS},
    )

    ok, msg = undo_last_operation(out_dir)

    assert ok is True, msg
    assert original.exists()


def test_undo_salin_tidak_menghapus_file_yang_diubah_pengguna(
    tmp_path: Path, make_image
) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    original = make_image(src_dir / "x.jpg")

    apply_organization(
        [PhotoItem(path=original, category=Category.BAGUS, reason="OK")],
        out_dir,
        FileActionMode.COPY,
        {Category.BAGUS},
    )
    copied = out_dir / "Bagus" / "x.jpg"
    sebelum = copied.stat().st_size
    copied.write_bytes(copied.read_bytes() + b"EDITAN-PENGGUNA")

    ok, msg = undo_last_operation(out_dir)

    assert copied.exists()
    assert copied.stat().st_size > sebelum
    assert ok is False
    assert "berubah" in msg.lower()
    assert original.exists()


def test_undo_pindah_tidak_mengembalikan_file_lain(
    tmp_path: Path, make_image
) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    original = make_image(src_dir / "y.jpg")

    apply_organization(
        [PhotoItem(path=original, category=Category.BAGUS, reason="OK")],
        out_dir,
        FileActionMode.MOVE,
        {Category.BAGUS},
    )
    moved = out_dir / "Bagus" / "y.jpg"
    moved.write_bytes(b"file lain yang ditaruh pengguna")

    ok, msg = undo_last_operation(out_dir)

    assert moved.exists()
    assert not original.exists()
    assert ok is False


def test_undo_journal_lama_tanpa_info_ukuran_tetap_jalan(
    tmp_path: Path, make_image
) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    original = make_image(src_dir / "lama.jpg")
    moved = out_dir / "Bagus" / "lama.jpg"
    out_dir.mkdir(parents=True, exist_ok=True)
    moved.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(original), str(moved))

    journal = out_dir / "undo_journal.20200101_000000.jsonl"
    journal.write_text(
        '{"action": "Pindahkan", "source": "%s", "destination": "%s", "category": "Bagus"}\n'
        % (str(original).replace("\\", "\\\\"), str(moved).replace("\\", "\\\\")),
        encoding="utf-8",
    )

    ok, msg = undo_last_operation(out_dir)

    assert ok is True, msg
    assert original.exists()


def test_kegagalan_satu_file_dicatat_tanpa_menghentikan_sisanya(
    tmp_path: Path, make_image
) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    # Folder kategori terhalang file: satu file gagal, file lain harus tetap jalan.
    (out_dir / "Bagus").write_text("bukan folder", encoding="utf-8")
    items = [
        PhotoItem(path=make_image(src_dir / "a.jpg"), category=Category.BAGUS, reason="OK"),
        PhotoItem(path=make_image(src_dir / "b.jpg"), category=Category.CUKUP, reason="OK"),
    ]

    status: dict[str, object] = {}
    success, errors, _ = apply_organization(
        items,
        out_dir,
        FileActionMode.COPY,
        {Category.BAGUS, Category.CUKUP},
        status_out=status,
    )

    assert success == 1
    assert errors == 1
    assert (out_dir / "Cukup" / "b.jpg").exists()
    failed = status["failed"]
    assert isinstance(failed, list)
    assert failed[0][0] == "a.jpg"


def test_raw_and_xmp_sidecars_paired_moved_renamed_and_undone(
    tmp_path: Path, make_image
) -> None:
    """Pasangan RAW+JPEG+XMP dari dua folder SD card (nama bentrok) tetap sinkron dan bisa di-undo."""
    card1 = tmp_path / "DCIM" / "100MSDCF"
    card2 = tmp_path / "DCIM" / "101MSDCF"
    out_dir = tmp_path / "Hasil"

    jpg1 = make_image(card1 / "DSC0001.JPG")
    raw1 = card1 / "DSC0001.ARW"
    xmp1 = card1 / "DSC0001.xmp"
    raw1.write_bytes(b"RAW-DATA-1" * 50)
    xmp1.write_text("<x:xmpmeta>1</x:xmpmeta>", encoding="utf-8")

    jpg2 = make_image(card2 / "DSC0001.JPG")
    raw2 = card2 / "DSC0001.ARW"
    xmp2 = card2 / "DSC0001.ARW.xmp"  # konvensi Darktable/Capture One
    raw2.write_bytes(b"RAW-DATA-2" * 60)
    xmp2.write_text("<x:xmpmeta>2</x:xmpmeta>", encoding="utf-8")

    it1 = PhotoItem(path=jpg1, category=Category.BAGUS, reason="OK")
    it2 = PhotoItem(path=jpg2, category=Category.BAGUS, reason="OK")
    attach_companion_files([it1, it2])

    assert set(it1.companion_files) == {raw1, xmp1}
    assert set(it2.companion_files) == {raw2, xmp2}

    status: dict[str, object] = {}
    success, errors, _ = apply_organization(
        [it1, it2],
        out_dir,
        FileActionMode.MOVE,
        {Category.BAGUS},
        status_out=status,
        include_raw_sidecars=True,
    )
    assert success == 2
    assert errors == 0
    assert status["companions"] == 4

    # Pasangan pertama: DSC0001.* ; pasangan kedua: DSC0001_1.* (stem tetap sinkron!)
    assert (out_dir / "Bagus" / "DSC0001.JPG").exists()
    assert (out_dir / "Bagus" / "DSC0001.ARW").read_bytes() == b"RAW-DATA-1" * 50
    assert (out_dir / "Bagus" / "DSC0001.xmp").exists()

    assert (out_dir / "Bagus" / "DSC0001_1.JPG").exists()
    assert (out_dir / "Bagus" / "DSC0001_1.ARW").read_bytes() == b"RAW-DATA-2" * 60
    assert (out_dir / "Bagus" / "DSC0001_1.ARW.xmp").exists()

    ok, msg = undo_last_operation(out_dir)
    assert ok is True, msg
    assert jpg1.exists() and raw1.exists() and xmp1.exists()
    assert jpg2.exists() and raw2.exists() and xmp2.exists()


def test_count_raw_only_files(tmp_path: Path) -> None:
    dcim = tmp_path / "RAW_ONLY"
    dcim.mkdir(parents=True)
    (dcim / "IMG_0001.CR3").write_bytes(b"CR3")
    (dcim / "DSC_0002.NEF").write_bytes(b"NEF")
    (dcim / "note.txt").write_text("catatan", encoding="utf-8")

    assert count_raw_only_files(dcim) == 2


def test_group_by_date_subfolders_and_undo(tmp_path: Path, make_image) -> None:
    from datetime import datetime

    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    jpg = make_image(src_dir / "IMG_100.JPG")
    raw = src_dir / "IMG_100.CR3"
    raw.write_bytes(b"RAW-CR3")

    it = PhotoItem(path=jpg, category=Category.BAGUS, reason="OK")
    it.metrics.exif_timestamp = datetime(2025, 11, 20, 9, 30, 0).timestamp()
    it.companion_files = [raw]

    success, errors, _ = apply_organization(
        [it],
        out_dir,
        FileActionMode.MOVE,
        {Category.BAGUS},
        include_raw_sidecars=True,
        group_by_date=True,
    )
    assert success == 1 and errors == 0
    expected_dir = out_dir / "Bagus" / "2025-11-20"
    assert (expected_dir / "IMG_100.JPG").exists()
    assert (expected_dir / "IMG_100.CR3").exists()

    ok, msg = undo_last_operation(out_dir)
    assert ok is True, msg
    assert jpg.exists() and raw.exists()
    assert not expected_dir.exists()


def test_kegagalan_pendamping_raw_dihitung_terpisah(
    tmp_path: Path, make_image, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tugas 1: gagal salin/pindah RAW pendamping dihitung terpisah dan tidak mengacaukan Undo."""
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    jpg = make_image(src_dir / "DSC0001.JPG")
    raw = src_dir / "DSC0001.ARW"
    xmp = src_dir / "DSC0001.xmp"
    raw.write_bytes(b"RAW-SONY" * 30)
    xmp.write_text("<x:xmpmeta>1</x:xmpmeta>", encoding="utf-8")

    item = PhotoItem(path=jpg, category=Category.BAGUS, reason="OK")
    attach_companion_files([item])

    real_copy2 = shutil.copy2

    def fail_arw_copy2(src: str, dst: str, *args, **kwargs):
        if str(src).lower().endswith(".arw"):
            raise OSError("disk penuh")
        return real_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", fail_arw_copy2)

    status: dict[str, object] = {}
    success, errors, _ = apply_organization(
        [item],
        out_dir,
        FileActionMode.COPY,
        {Category.BAGUS},
        status_out=status,
        include_raw_sidecars=True,
    )

    assert success == 1
    assert errors == 0  # error_count khusus foto utama
    assert status.get("companions") == 1  # XMP berhasil disalin
    assert status.get("companion_errors") == 1
    assert not (out_dir / "Bagus" / "DSC0001.ARW").exists()
    failed = status.get("failed", [])
    assert isinstance(failed, list)
    assert any(name == "DSC0001.ARW" and "disk penuh" in reason for name, reason in failed)

    ok, msg = undo_last_operation(out_dir)
    assert ok is True, msg
    assert not (out_dir / "Bagus" / "DSC0001.JPG").exists()
    assert not (out_dir / "Bagus" / "DSC0001.xmp").exists()
    assert jpg.exists() and raw.exists() and xmp.exists()


def test_move_pendamping_gagal_melaporkan_raw_tertinggal(
    tmp_path: Path, make_image, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tugas 1: mode Pindahkan yang gagal memindah RAW harus menandai RAW tertinggal & bisa di-Undo."""
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    jpg = make_image(src_dir / "DSC0001.JPG")
    raw = src_dir / "DSC0001.ARW"
    xmp = src_dir / "DSC0001.xmp"
    raw.write_bytes(b"RAW-SONY" * 30)
    xmp.write_text("<x:xmpmeta>1</x:xmpmeta>", encoding="utf-8")

    item = PhotoItem(path=jpg, category=Category.BAGUS, reason="OK")
    attach_companion_files([item])

    real_move = shutil.move

    def fail_arw_move(src: str, dst: str, *args, **kwargs):
        if str(src).lower().endswith(".arw"):
            raise OSError("akses ditolak")
        return real_move(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "move", fail_arw_move)

    status: dict[str, object] = {}
    success, errors, _ = apply_organization(
        [item],
        out_dir,
        FileActionMode.MOVE,
        {Category.BAGUS},
        status_out=status,
        include_raw_sidecars=True,
    )

    assert success == 1
    assert errors == 0
    assert status.get("companion_errors") == 1
    left_in_source = status.get("companion_left_in_source")
    assert isinstance(left_in_source, list) and "DSC0001.ARW" in left_in_source
    assert raw.exists() and not jpg.exists()

    # Pulihkan shutil.move dan pastikan Undo tetap berhasil tanpa error pada entri ARW yang gagal
    monkeypatch.setattr(shutil, "move", real_move)
    ok, msg = undo_last_operation(out_dir)
    assert ok is True, msg
    assert jpg.exists() and raw.exists() and xmp.exists()


def test_file_hilang_dicatat_tidak_dilewati_diam_diam(tmp_path: Path, make_image) -> None:
    """Tugas 3: file yang dihapus antara scan dan Rapikan wajib dicatat & tidak membuat journal kosong."""
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    p_hilang = make_image(src_dir / "hilang.jpg")
    item = PhotoItem(path=p_hilang, category=Category.BAGUS, reason="OK")
    p_hilang.unlink()

    status: dict[str, object] = {}
    success, errors, log_path = apply_organization(
        [item],
        out_dir,
        FileActionMode.COPY,
        {Category.BAGUS},
        status_out=status,
    )

    assert success == 0
    assert errors == 0
    assert status.get("missing_count") == 1
    failed = status.get("failed", [])
    assert isinstance(failed, list)
    assert any(
        name == "hilang.jpg" and "tidak ditemukan" in reason.lower()
        for name, reason in failed
    )
    assert not log_path.exists()
