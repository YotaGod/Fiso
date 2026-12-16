"""Uji ketahanan pemakaian nyata oleh fotografer.

Fokus: file yang sah tetapi "tidak biasa" tidak boleh dianggap rusak, satu file
bermasalah tidak boleh menghentikan seluruh pemindaian, dan thumbnail yang
tertulis setengah tidak boleh dipakai selamanya.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from PIL import Image

from core.analyzer import analyze_single_photo, create_thumbnail
from core.models import Category, ScanConfig, SharpnessPreset
from ui import workers


def _png_dengan_header_saja(path: Path, width: int, height: int) -> Path:
    """PNG berisi IHDR + IDAT kosong; cukup untuk menguji batas resolusi."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # RGB 8-bit
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", b"")
        + chunk(b"IEND", b"")
    )
    return path


def test_foto_100mp_bukan_tidak_terbaca(tmp_path: Path) -> None:
    """Fuji GFX 100 / Hasselblad 100 MP harus dianalisis, bukan dibuang."""
    p = tmp_path / "100mp.jpg"
    Image.new("L", (11648, 8736), 128).save(p, format="JPEG", quality=20)

    item = analyze_single_photo(p, tmp_path / "cache", SharpnessPreset.STANDAR)

    assert item.category is not Category.TIDAK_TERBACA, item.reason
    assert "terlalu besar" not in item.reason.lower()
    assert (item.metrics.width, item.metrics.height) == (11648, 8736)


def test_resolusi_di_atas_batas_aman_ditolak_dengan_alasan_jelas(tmp_path: Path) -> None:
    p = _png_dengan_header_saja(tmp_path / "raksasa.png", 20000, 15000)  # 300 MP

    item = analyze_single_photo(p, tmp_path / "cache", SharpnessPreset.STANDAR)

    assert item.category is Category.TIDAK_TERBACA
    assert item.excluded is True
    assert "melebihi" in item.reason.lower()


def test_error_tak_terduga_pada_satu_file_tidak_naik_ke_pemanggil(
    tmp_path: Path, make_image, monkeypatch
) -> None:
    p = make_image(tmp_path / "foto.jpg")

    def boom(*args, **kwargs):
        raise RuntimeError("decoder aneh")

    monkeypatch.setattr("core.analyzer.compute_image_metrics", boom)

    item = analyze_single_photo(p, tmp_path / "cache", SharpnessPreset.STANDAR)

    assert item.category is Category.TIDAK_TERBACA
    assert item.excluded is True
    assert "decoder aneh" in item.reason


def test_scan_worker_lanjut_walau_satu_file_gagal(
    tmp_path: Path, make_image, monkeypatch
) -> None:
    make_image(tmp_path / "a.jpg")
    make_image(tmp_path / "b.jpg")
    asli = workers._analyze_task

    def flaky(path: Path, cache_dir: Path, preset):
        if path.name == "a.jpg":
            raise RuntimeError("gagal baca a")
        return asli(path, cache_dir, preset)

    monkeypatch.setattr(workers, "_analyze_task", flaky)

    config = ScanConfig(
        source_dir=tmp_path,
        output_dir=tmp_path / "hasil",
        enabled_categories={Category.CUKUP},
    )
    worker = workers.ScanWorker(config, tmp_path / "cache")
    hasil: dict[str, object] = {}
    worker.signals.finished.connect(
        lambda items, cancelled: hasil.update(items=items, cancelled=cancelled)
    )
    worker.signals.error.connect(lambda msg: hasil.update(error=msg))

    worker.run()

    assert "error" not in hasil, hasil.get("error")
    items = hasil["items"]
    assert len(items) == 2
    gagal = [it for it in items if it.category is Category.TIDAK_TERBACA]
    assert len(gagal) == 1
    assert gagal[0].path.name == "a.jpg"
    assert gagal[0].excluded is True


def test_thumbnail_kosong_dibuat_ulang(tmp_path: Path, make_image) -> None:
    p = make_image(tmp_path / "foto.jpg")
    cache = tmp_path / "cache"

    thumb = create_thumbnail(Image.open(p), p, cache)
    thumb.write_bytes(b"")

    thumb2 = create_thumbnail(Image.open(p), p, cache)

    assert thumb2 == thumb
    assert thumb2.stat().st_size > 0
    Image.open(thumb2).verify()
