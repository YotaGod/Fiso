"""Unit tests for EXIF extraction (IFD0, sub-IFD 0x8769, OffsetTimeOriginal)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core.analyzer import extract_exif_info


def test_exif_subifd_datetime_original(tmp_path: Path, make_image) -> None:
    p = make_image(
        tmp_path / "cam.jpg",
        exif_ifd0={0x010F: "Canon", 0x0110: "EOS R6", 0x0131: "Canon Digital"},
        exif_subifd={36867: "2024:05:01 10:00:00", 36881: "+07:00"},
    )
    has_cam, ts, software = extract_exif_info(Image.open(p))
    assert has_cam is True
    assert ts is not None
    assert software == "Canon Digital"


def test_exif_fallback_to_ifd0_datetime(tmp_path: Path, make_image) -> None:
    p = make_image(
        tmp_path / "ifd0_only.jpg",
        exif_ifd0={306: "2024:06:15 12:30:00"},
    )
    has_cam, ts, _ = extract_exif_info(Image.open(p))
    assert has_cam is False
    assert ts is not None


def test_dimensi_metrik_mengikuti_orientasi_exif(tmp_path: Path, make_image) -> None:
    """Foto potret (tag Orientation=6) harus dilaporkan 600x400, bukan 400x600."""
    from core.analyzer import analyze_single_photo
    from core.models import SharpnessPreset

    p = make_image(
        tmp_path / "potret.jpg",
        size=(400, 600),
        exif_ifd0={0x0112: 6},
    )

    item = analyze_single_photo(p, tmp_path / "cache", SharpnessPreset.STANDAR)

    assert (item.metrics.width, item.metrics.height) == (600, 400)


def test_exif_null_bytes_and_subsec_burst(tmp_path: Path, make_image) -> None:
    """String EXIF kamera dengan null-byte tetap ter-parse beserta SubSecTimeOriginal."""
    p1 = make_image(
        tmp_path / "burst_a.jpg",
        exif_ifd0={0x010F: "\x00\x00", 0x0131: "Nikon Transfer 2\x00"},
        exif_subifd={
            36867: "2025:08:10 14:20:30\x00",
            37521: "15\x00",
            36881: "+07:00\x00",
        },
    )
    p2 = make_image(
        tmp_path / "burst_b.jpg",
        exif_ifd0={0x010F: "NIKON CORPORATION\x00"},
        exif_subifd={
            36867: "2025:08:10 14:20:30\x00",
            37521: "65\x00",
            36881: "+07:00\x00",
        },
    )
    has_cam1, ts1, sw1 = extract_exif_info(Image.open(p1))
    has_cam2, ts2, _ = extract_exif_info(Image.open(p2))

    assert has_cam1 is False  # null-padded Make kosong tidak dianggap kamera
    assert sw1 == "Nikon Transfer 2"
    assert has_cam2 is True
    assert ts1 is not None and ts2 is not None
    assert abs((ts2 - ts1) - 0.50) < 1e-3
