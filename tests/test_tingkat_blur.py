"""Regresi empat tingkat kualitas: Bagus / Cukup / Buram / Sangat Buram.

Data acuan: triplet `_F` / `_M` / `_S` pada dataset/Testing (380x380). Dari 350
adegan, urutan F < M < S konsisten di 350/350, jadi penamaan ini dipakai sebagai
label: F = sangat buram, M = buram, S = cukup (380 px tidak mungkin "Bagus").
Fixtures di tests/data/tingkat_blur hanya pengunci regresi, bukan bukti akurasi;
angka akurasi diukur oleh tools/evaluate_levels.py pada seluruh dataset.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from core.analyzer import analyze_single_photo, classify_technical_quality
from core.duplicate_finder import mark_duplicates
from core.file_manager import CATEGORY_FOLDER_NAMES, discover_images
from core.models import Category, PhotoMetrics, SharpnessPreset

FIXTURE_DIR = Path(__file__).resolve().parent / "data" / "tingkat_blur"
DATASET_DIR = Path(__file__).resolve().parent.parent / "dataset" / "Testing"

SANGAT_BURAM = getattr(Category, "SANGAT_BURAM", None)


def _tingkat(path: Path) -> str:
    m = re.search(r"_(F|M|S)\.jpg$", path.name)
    assert m, f"nama fixture tidak sesuai pola: {path.name}"
    return m.group(1)


def _metrics(**overrides) -> PhotoMetrics:
    base = {
        "width": 4000,
        "height": 3000,
        "analysis_width": 1024,
        "analysis_height": 768,
        "sharpness_ratio": 40.0,
        "brightness_mean": 128.0,
        "contrast_std": 30.0,
        "underexposed_ratio": 0.0,
        "overexposed_ratio": 0.0,
    }
    base.update(overrides)
    return PhotoMetrics(**base)


def test_kategori_empat_tingkat_tersedia() -> None:
    assert SANGAT_BURAM is not None, "Category.SANGAT_BURAM harus ada"
    assert Category.DUPLIKAT.value == "Duplikat"
    assert Category.SCREENSHOT.value == "Screenshot"


def test_folder_untuk_setiap_kategori() -> None:
    assert set(CATEGORY_FOLDER_NAMES) == set(Category)


def test_ambang_empat_tingkat_berurutan() -> None:
    from core.analyzer import _load_thresholds

    for preset in SharpnessPreset:
        th = _load_thresholds(preset)
        assert 0.0 < th["sangat_buram_ratio"] < th["blur_ratio"] < th["good_ratio"], (
            preset,
            th,
        )


def test_tiga_tingkat_blur_dari_foto_asli(tmp_path: Path) -> None:
    """Foto 380 px nyata: F -> Sangat Buram, M -> Buram, S -> Cukup."""
    expected = {
        "F": Category.SANGAT_BURAM,
        "M": Category.BURAM,
        "S": Category.CUKUP,
    }
    cache_dir = tmp_path / ".cache"
    hasil: dict[str, dict[str, float]] = {}
    for path in sorted(FIXTURE_DIR.glob("*.jpg")):
        tingkat = _tingkat(path)
        item = analyze_single_photo(path, cache_dir, SharpnessPreset.STANDAR)
        assert item.category is expected[tingkat], (
            f"{path.name}: rasio {item.metrics.sharpness_ratio:.2f} "
            f"diklasifikasi {item.category.value}, seharusnya {expected[tingkat].value} "
            f"({item.reason})"
        )
        hasil.setdefault(path.stem.split("_")[0], {})[tingkat] = item.metrics.sharpness_ratio

    for adegan, nilai in hasil.items():
        assert nilai["F"] < nilai["M"] < nilai["S"], (adegan, nilai)


def test_rasio_sangat_buram() -> None:
    category, reason = classify_technical_quality(
        _metrics(sharpness_ratio=1.0), SharpnessPreset.STANDAR
    )
    assert category is Category.SANGAT_BURAM
    assert "sangat buram" in reason.lower()
    assert "3.0" in reason


def test_rasio_buram() -> None:
    category, reason = classify_technical_quality(
        _metrics(sharpness_ratio=4.0), SharpnessPreset.STANDAR
    )
    assert category is Category.BURAM
    assert "5.3" in reason


def test_rasio_di_atas_buram_adalah_cukup() -> None:
    category, _ = classify_technical_quality(
        _metrics(sharpness_ratio=6.0), SharpnessPreset.STANDAR
    )
    assert category is Category.CUKUP


def test_screenshot_punya_kategori_sendiri() -> None:
    category, reason = classify_technical_quality(
        _metrics(is_screenshot=True), SharpnessPreset.STANDAR
    )
    assert category is Category.SCREENSHOT
    assert "screenshot" in reason.lower()


def test_duplikat_memakai_kategori_duplikat(tmp_path: Path) -> None:
    from PIL import Image

    paths = []
    for nama in ("a.jpg", "b.jpg"):
        p = tmp_path / nama
        Image.new("RGB", (640, 480), (40, 80, 120)).save(p, quality=95)
        paths.append(p)

    item_a = analyze_single_photo(paths[0], tmp_path / ".cache", SharpnessPreset.STANDAR)
    item_b = analyze_single_photo(paths[1], tmp_path / ".cache", SharpnessPreset.STANDAR)
    mark_duplicates([item_a, item_b])

    kategori = {item_a.category, item_b.category}
    assert Category.DUPLIKAT in kategori
    assert Category.SCREENSHOT not in kategori


def test_discover_images_melewati_folder_kategori_lama(tmp_path: Path) -> None:
    from PIL import Image

    for nama in ("Bagus", "Sangat Buram", "Duplikat", "Screenshot", "Duplikat & Screenshot", "Buram (Blur)"):
        folder = tmp_path / nama
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), (10, 10, 10)).save(folder / f"isi_{nama}.jpg")

    found = discover_images(tmp_path)
    assert found == [], [p.name for p in found]


@pytest.mark.skipif(not DATASET_DIR.exists(), reason="dataset/Testing tidak tersedia")
def test_akurasi_tiga_tingkat_pada_sampel_dataset(tmp_path: Path) -> None:
    """Sampel deterministik 1/11 file: F+M harus tertangkap, S tidak.

    Ambang 0.75 memberi ruang variasi sampel; angka penuh diukur oleh
    tools/evaluate_levels.py (1050 file).
    """
    files = sorted(p for p in DATASET_DIR.glob("*.jpg") if not p.name.startswith("Duplikat"))
    sample = files[::11]

    expected = {
        "F": Category.SANGAT_BURAM,
        "M": Category.BURAM,
        "S": Category.CUKUP,
    }
    benar = 0
    salah: list[str] = []
    cache_dir = tmp_path / ".cache"
    for path in sample:
        m = re.search(r"_(F|M|S)_(?:jpg|JPG|jpeg|JPEG)\.rf\.", path.name)
        if not m:
            continue
        tingkat = m.group(1).upper()
        item = analyze_single_photo(path, cache_dir, SharpnessPreset.STANDAR)
        if item.category is expected[tingkat]:
            benar += 1
        else:
            salah.append(
                f"{path.name}: {item.metrics.sharpness_ratio:.2f} -> {item.category.value}"
            )

    akurasi = benar / max(len(sample), 1)
    assert akurasi >= 0.75, f"akurasi sampel {akurasi:.2%}; contoh salah:\n" + "\n".join(salah[:10])
