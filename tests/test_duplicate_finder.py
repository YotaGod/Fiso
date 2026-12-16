"""Unit tests for core.duplicate_finder (Unicode paths, aspect ratio, LSH, progress/cancel)."""

from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw

from core.analyzer import compute_image_metrics
from core.duplicate_finder import _lsh_bands, mark_duplicates
from core.models import Category, PhotoItem


def _make_scene(path: Path, size: tuple[int, int]) -> PhotoItem:
    img = Image.new("RGB", size, color=(30, 60, 90))
    draw = ImageDraw.Draw(img)
    w, h = size
    draw.rectangle([w // 4, h // 4, (3 * w) // 4, (3 * h) // 4], fill=(220, 180, 50))
    img.save(path, format="JPEG", quality=95)
    metrics, _ = compute_image_metrics(img, path)
    return PhotoItem(path=path, category=Category.BAGUS, reason="OK", metrics=metrics)


def test_non_ascii_unicode_path_dedup(tmp_path: Path) -> None:
    p1 = tmp_path / "foto_liburan_ñ.jpg"
    p2 = tmp_path / "foto_liburan_ñ_copy.jpg"
    it1 = _make_scene(p1, (800, 600))
    it2 = _make_scene(p2, (800, 600))

    res = mark_duplicates([it1, it2])
    dups = [it for it in res if it.category == Category.DUPLIKAT]
    assert len(dups) == 1


def test_different_aspect_ratio_not_marked_duplicate(tmp_path: Path) -> None:
    p_4_3 = tmp_path / "scene_4_3.jpg"
    p_16_9 = tmp_path / "scene_16_9.jpg"
    it1 = _make_scene(p_4_3, (800, 600))
    it2 = _make_scene(p_16_9, (1280, 720))

    res = mark_duplicates([it1, it2])
    dups = [it for it in res if it.category == Category.DUPLIKAT]
    assert len(dups) == 0


def test_progress_and_cancel_callbacks(tmp_path: Path) -> None:
    items = [_make_scene(tmp_path / f"img_{i}.jpg", (400, 300)) for i in range(4)]
    calls: list[tuple[int, int]] = []

    mark_duplicates(
        items,
        progress_cb=lambda d, t: calls.append((d, t)),
        should_cancel=lambda: len(calls) >= 2,
    )
    assert len(calls) == 2


def test_lsh_recall_at_threshold() -> None:
    rng = random.Random(42)
    for dist in (6, 8):
        hits = 0
        for _ in range(1000):
            val = rng.getrandbits(64)
            flip_bits = rng.sample(range(64), dist)
            val2 = val
            for b in flip_bits:
                val2 ^= 1 << b
            b1 = set(_lsh_bands(f"{val:016x}"))
            b2 = set(_lsh_bands(f"{val2:016x}"))
            if b1 & b2:
                hits += 1
        assert hits >= 990, f"Recall at distance {dist} too low: {hits}/1000"


def test_burst_hamming_8_detected(tmp_path: Path) -> None:
    it1 = _make_scene(tmp_path / "burst_1.jpg", (800, 600))
    it2 = _make_scene(tmp_path / "burst_2.jpg", (800, 600))
    it1.metrics.exif_timestamp = 1700000000.0
    it2.metrics.exif_timestamp = 1700000002.0
    # Force phash/dhash distance = 8 (flip 8 bits)
    h1 = int(it1.metrics.phash, 16)
    h2 = h1 ^ 0xFF  # 8 bits flipped in one byte
    it2.metrics.phash = f"{h2:016x}"
    it2.metrics.dhash = f"{h2:016x}"

    res = mark_duplicates([it1, it2], hamming_threshold=6, burst_hamming_threshold=8)
    dups = [it for it in res if it.category == Category.DUPLIKAT]
    assert len(dups) == 1


def test_sharp_small_beats_blurry_large(tmp_path: Path) -> None:
    blurry_large = _make_scene(tmp_path / "blurry_large.jpg", (3200, 2000))
    blurry_large.category = Category.CUKUP
    blurry_large.metrics.sharpness_ratio = 3.35

    sharp_small = _make_scene(tmp_path / "sharp_small.jpg", (1600, 1000))
    sharp_small.category = Category.BAGUS
    sharp_small.metrics.sharpness_ratio = 109.38
    sharp_small.metrics.phash = blurry_large.metrics.phash
    sharp_small.metrics.dhash = blurry_large.metrics.dhash

    mark_duplicates([blurry_large, sharp_small])
    assert sharp_small.category == Category.BAGUS
    assert sharp_small.duplicate_of is None
    assert blurry_large.category == Category.DUPLIKAT
    assert blurry_large.duplicate_of == sharp_small.path


def test_primary_prefers_bagus_over_screenshot(tmp_path: Path) -> None:
    ss = _make_scene(tmp_path / "ss.png", (1920, 1080))
    ss.category = Category.SCREENSHOT
    bagus = _make_scene(tmp_path / "bagus.jpg", (1920, 1080))
    bagus.category = Category.BAGUS
    bagus.metrics.phash = ss.metrics.phash
    bagus.metrics.dhash = ss.metrics.dhash

    mark_duplicates([ss, bagus])
    assert bagus.category == Category.BAGUS
    assert ss.duplicate_of == bagus.path


def test_group_all_buram_keeps_largest(tmp_path: Path) -> None:
    small = _make_scene(tmp_path / "small.jpg", (800, 600))
    small.category = Category.BURAM
    large = _make_scene(tmp_path / "large.jpg", (1600, 1200))
    large.category = Category.BURAM
    large.metrics.phash = small.metrics.phash
    large.metrics.dhash = small.metrics.dhash

    mark_duplicates([small, large])
    assert large.category == Category.BURAM
    assert large.duplicate_of is None
    assert small.category == Category.DUPLIKAT
    assert small.duplicate_of == large.path
