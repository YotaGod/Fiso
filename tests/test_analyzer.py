"""Unit tests for core.analyzer EXIF sub-IFD and screenshot detection."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from core.analyzer import detect_screenshot, extract_exif_info


def test_non_screenshot_filenames_with_ss_substring() -> None:
    for name in ("class_01.jpg", "Kiss_me.jpg", "grass_hopper.jpg"):
        assert detect_screenshot(Path(name), 1200, 900, False) is False


def test_screenshot_filenames() -> None:
    assert detect_screenshot(Path("Screenshot_2024-01-01.png"), 1080, 1920, False) is True
    assert detect_screenshot(Path("ss_12.png"), 800, 600, False) is True


def test_jpeg_with_software_screenshot() -> None:
    assert detect_screenshot(Path("photo.jpg"), 1920, 1080, False, software="Screenshot") is True


def test_jpeg_1920x1080_export_without_exif_is_not_screenshot() -> None:
    assert detect_screenshot(Path("export.jpg"), 1920, 1080, False) is False


def test_exif_datetime_original_in_sub_ifd(tmp_path: Path) -> None:
    img_path = tmp_path / "exif_subifd.jpg"
    img = Image.new("RGB", (100, 100), color="white")
    ex = img.getexif()
    ex[0x8769] = {36867: "2024:05:01 10:00:00"}
    img.save(img_path, exif=ex.tobytes())

    loaded = Image.open(img_path)
    has_cam, ts, software = extract_exif_info(loaded)
    assert has_cam is False
    assert ts is not None
    assert software is None
