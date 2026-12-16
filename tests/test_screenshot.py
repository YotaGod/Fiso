"""Unit tests for screenshot detection."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.analyzer import detect_screenshot


def test_non_screenshot_ss_in_middle() -> None:
    for name in ("class_01.jpg", "Kiss_me.jpg", "grass_hopper.jpg"):
        assert detect_screenshot(Path(name), 1200, 900, False) is False


def test_screenshot_by_name_and_software() -> None:
    assert detect_screenshot(Path("Screenshot_2024-01-01.png"), 1080, 1920, False) is True
    assert detect_screenshot(Path("ss_12.png"), 800, 600, False) is True
    assert detect_screenshot(Path("clip.jpg"), 1920, 1080, False, software="Greenshot") is True


def test_jpeg_export_1920x1080_no_exif_is_false() -> None:
    assert detect_screenshot(Path("export.jpg"), 1920, 1080, False) is False


@pytest.mark.parametrize(
    ("filename", "w", "h", "has_cam", "expected"),
    [
        ("Screenshot (1).png", 1920, 1080, False, True),
        ("Screen Shot 2026-01-01 at 10.00.png", 1920, 1080, False, True),
        ("IMG_1234.PNG", 1170, 2532, False, True),
        ("image.png", 1170, 2532, False, True),
        ("IMG_1234.PNG", 4032, 3024, False, False),
        ("foto_ekspor.png", 3840, 2160, False, False),
        ("export.jpg", 1920, 1080, False, False),
    ],
)
def test_screenshot_matrix(filename: str, w: int, h: int, has_cam: bool, expected: bool) -> None:
    assert detect_screenshot(Path(filename), w, h, has_cam) is expected


def test_png_export_at_screen_resolution_is_not_screenshot() -> None:
    """Ekspor foto ke PNG 4K/1080p tanpa EXIF bukan screenshot.

    Aturan lama ("PNG + resolusi layar persis") memberi false positive pada
    ekspor foto. Karena aplikasi MEMINDAHKAN file ke folder kategori, foto asli
    tidak boleh masuk "Screenshot"; salah deteksi di sini berisiko
    menghapus foto yang masih bagus.
    """
    for width, height in ((3840, 2160), (1920, 1080), (2560, 1440), (1080, 1920)):
        assert detect_screenshot(Path("foto_ekspor.png"), width, height, False) is False


def test_lightroom_tall_png_export_is_not_screenshot() -> None:
    """Ekspor PNG portrait tinggi (rasio >= 2.0) dari Lightroom tidak boleh dianggap screenshot."""
    assert (
        detect_screenshot(
            Path("klien_story.png"),
            1080,
            2400,
            False,
            software="Adobe Photoshop Lightroom Classic 13.2 (Windows)",
        )
        is False
    )
