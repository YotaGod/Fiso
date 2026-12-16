"""Unit tests for sharpness_ratio, blur grading, downscale stability, and presets.

Definisi yang dipakai aplikasi: ketajaman dinilai pada skala analisis 1024 px
(dinormalisasi oleh sigma_eff untuk gambar lebih kecil).
  - Sangat Buram : rasio < 3.0  (setara blur efektif >= 3 px @1024)
  - Buram        : 3.0 <= rasio < 5.3
  - Cukup        : 5.3 <= rasio < 30.0
  - Bagus        : rasio >= 30.0 plus gerbang resolusi/pencahayaan/kontras
Foto 1920x1200 dengan GaussianBlur(3) baru setara 1,6 px pada skala analisis
(masuk pita Buram); supaya benar-benar Sangat Buram, radius harus diskalakan ke
ukuran foto. Ini yang diuji di bawah.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import core.analyzer as analyzer
from core.analyzer import (
    _load_thresholds,
    analyze_single_photo,
    classify_technical_quality,
    sharpness_ratio,
)
from core.models import Category, PhotoMetrics, SharpnessPreset

ANALYSIS_EDGE = 1024

# Dua tingkat "buram": Buram (5.3) dan Sangat Buram (3.0). Banyak uji lama hanya
# peduli "terdeteksi buram atau tidak", jadi keduanya digabung di sini.
BURAM_CATEGORIES = {Category.BURAM, Category.SANGAT_BURAM}


def blur_for_analysis(width: int, height: int, radius_at_analysis: float) -> float:
    """Radius blur pada ukuran asli yang setara `radius_at_analysis` px @1024."""
    return radius_at_analysis * max(width, height) / ANALYSIS_EDGE


def test_sharp_vs_blur_classification(tmp_path: Path, make_image) -> None:
    sharp_p = make_image(tmp_path / "sharp.jpg", size=(800, 600), sharp=True)
    blur_p = make_image(tmp_path / "blur.jpg", size=(800, 600), sharp=False)
    cache_dir = tmp_path / ".cache"

    sharp_item = analyze_single_photo(sharp_p, cache_dir, SharpnessPreset.STANDAR)
    blur_item = analyze_single_photo(blur_p, cache_dir, SharpnessPreset.STANDAR)

    assert sharp_item.metrics.laplacian_var > blur_item.metrics.laplacian_var
    assert blur_item.category in BURAM_CATEGORIES
    assert sharp_item.metrics.analysis_width == 800  # never upscale


def test_high_contrast_blur_is_buram(tmp_path: Path, make_image) -> None:
    width, height = 1920, 1200
    src_p = make_image(tmp_path / "hc_sharp.jpg", size=(width, height), sharp=True)
    blur_p = tmp_path / "hc_blur.jpg"
    radius = blur_for_analysis(width, height, 3.0)
    Image.open(src_p).filter(ImageFilter.GaussianBlur(radius=radius)).save(blur_p, quality=95)

    item = analyze_single_photo(blur_p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.category in BURAM_CATEGORIES


def test_blur_grading(tmp_path: Path, make_image) -> None:
    width, height = 1200, 900
    src_p = make_image(tmp_path / "base.jpg", size=(width, height), sharp=True)
    base_img = Image.open(src_p)
    cache_dir = tmp_path / ".cache"

    results = {}
    for radius_at_analysis in (0, 1.5, 3, 6):
        p = tmp_path / f"r_{radius_at_analysis}.jpg"
        if radius_at_analysis == 0:
            img = base_img
        else:
            radius = blur_for_analysis(width, height, radius_at_analysis)
            img = base_img.filter(ImageFilter.GaussianBlur(radius=radius))
        img.save(p, quality=95)
        results[radius_at_analysis] = analyze_single_photo(
            p, cache_dir, SharpnessPreset.STANDAR
        )

    assert results[0].category not in BURAM_CATEGORIES
    assert results[3].category in BURAM_CATEGORIES
    assert results[6].category in BURAM_CATEGORIES
    assert results[3].metrics.sharpness_ratio < results[1.5].metrics.sharpness_ratio


def test_label_stable_across_downscale(tmp_path: Path, make_image) -> None:
    src_p = make_image(tmp_path / "orig_2400.jpg", size=(2400, 1600), sharp=True)
    orig = Image.open(src_p)
    cache_dir = tmp_path / ".cache"

    items = []
    for w, h in ((2400, 1600), (1600, 1067), (1024, 683)):
        p = tmp_path / f"ds_{w}.jpg"
        orig.resize((w, h), Image.Resampling.LANCZOS).save(p, quality=95)
        items.append(analyze_single_photo(p, cache_dir, SharpnessPreset.STANDAR))

    ratios = [it.metrics.sharpness_ratio for it in items]
    spread = (max(ratios) - min(ratios)) / max(ratios)
    assert spread < 0.20, f"rasio berubah {spread:.0%} antar resolusi: {ratios}"

    # Skor ketajaman tidak boleh berubah; label boleh turun ke Cukup HANYA karena
    # aturan resolusi minimum 720 px, dan tidak boleh pernah menjadi Buram/Sangat Buram.
    assert all(it.category not in BURAM_CATEGORIES for it in items)
    for (w, h), it in zip(((2400, 1600), (1600, 1067), (1024, 683)), items, strict=True):
        if min(w, h) < 720:
            assert it.category != Category.BAGUS


def test_flat_region_ratio_is_zero() -> None:
    flat = np.full((128, 128), 128, dtype=np.uint8)
    assert sharpness_ratio(flat) == 0.0


def test_flat_center_does_not_inflate_sharpness(tmp_path: Path) -> None:
    """ROI tengah yang polos dulu menghasilkan rasio 181.769 dan membuat foto buram 'Bagus'."""
    size = (1024, 768)
    img = Image.new("RGB", size, color=(128, 128, 128))
    draw = ImageDraw.Draw(img)
    w, h = size
    for y in range(0, h, 16):
        for x in range(0, w, 16):
            if x < w // 4 or x >= 3 * w // 4 or y < h // 4 or y >= 3 * h // 4:
                draw.rectangle([x, y, x + 7, y + 7], fill=(250, 250, 250))
    path = tmp_path / "flat_center.jpg"
    img.save(path, quality=95)

    item = analyze_single_photo(path, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.metrics.sharpness_ratio < 200
    assert item.category not in BURAM_CATEGORIES


def test_preset_direction(tmp_path: Path, make_image) -> None:
    p = make_image(tmp_path / "soft.jpg", size=(1024, 768), sharp=True)
    soft_p = tmp_path / "soft_r2.jpg"
    Image.open(p).filter(ImageFilter.GaussianBlur(radius=2)).save(soft_p, quality=95)
    cache_dir = tmp_path / ".cache"

    it_longgar = analyze_single_photo(soft_p, cache_dir, SharpnessPreset.LONGGAR)
    it_ketat = analyze_single_photo(soft_p, cache_dir, SharpnessPreset.KETAT)
    assert it_longgar.metrics.sharpness_ratio == it_ketat.metrics.sharpness_ratio


def _add_noise(img: Image.Image, sigma: float, seed: int = 42) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.array(img, dtype=np.float32)
    noisy = np.clip(arr + rng.normal(0.0, sigma, size=arr.shape), 0, 255).astype(np.uint8)
    return Image.fromarray(noisy)


def test_noisy_blur_stays_buram(tmp_path: Path, make_image) -> None:
    src_p = make_image(tmp_path / "sharp.jpg", size=(1024, 640), sharp=True)
    blurred = Image.open(src_p).filter(ImageFilter.GaussianBlur(radius=6.0))
    noisy_blur = _add_noise(blurred, sigma=8.0)
    p = tmp_path / "blur6_noise8.jpg"
    noisy_blur.save(p, quality=95)

    item = analyze_single_photo(p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.category in BURAM_CATEGORIES


def test_sharp_with_noise_not_buram(tmp_path: Path, make_image) -> None:
    src_p = make_image(tmp_path / "sharp.jpg", size=(1024, 640), sharp=True)
    base = Image.open(src_p)
    cache_dir = tmp_path / ".cache"

    for sigma in (8.0, 16.0):
        p = tmp_path / f"sharp_noise_{int(sigma)}.jpg"
        _add_noise(base, sigma=sigma).save(p, quality=95)
        item = analyze_single_photo(p, cache_dir, SharpnessPreset.STANDAR)
        assert item.category not in BURAM_CATEGORIES


def _make_2d_textured_image(seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    base = rng.normal(128, 35, (640, 1024, 3)).clip(0, 255).astype(np.uint8)
    pil_base = Image.fromarray(base).filter(ImageFilter.GaussianBlur(radius=0.8))
    draw = ImageDraw.Draw(pil_base)
    draw.rectangle([200, 120, 820, 520], outline=(240, 220, 60), width=4)
    draw.line([(100, 50), (920, 590)], fill=(255, 255, 255), width=3)
    return pil_base


def test_sharp_2d_texture_not_buram(tmp_path: Path) -> None:
    pil_base = _make_2d_textured_image()
    sharp_p = tmp_path / "sharp_2d.jpg"
    pil_base.save(sharp_p, quality=95)
    item = analyze_single_photo(sharp_p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.category not in BURAM_CATEGORIES


def test_sharp_photo_not_flagged_by_direction_check(tmp_path: Path, make_image) -> None:
    p = make_image(tmp_path / "sharp_clean.jpg", size=(1024, 640), sharp=True)
    item = analyze_single_photo(p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.category not in BURAM_CATEGORIES


def test_directional_content_control(tmp_path: Path) -> None:
    # Kontrol horizon dan pagar vertikal dengan blur lembut 0.8 px agar rasio <= 60
    cache_dir = tmp_path / ".cache"

    horizon = Image.new("RGB", (1024, 640), color=(90, 120, 150))
    d_h = ImageDraw.Draw(horizon)
    for y in range(200, 440, 24):
        d_h.line([(0, y), (1024, y)], fill=(170, 185, 200), width=4)
    p_h = tmp_path / "horizon_control.jpg"
    horizon.filter(ImageFilter.GaussianBlur(radius=0.8)).save(p_h, quality=95)
    it_h = analyze_single_photo(p_h, cache_dir, SharpnessPreset.STANDAR)
    assert it_h.category not in BURAM_CATEGORIES
    assert it_h.metrics.sharpness_ratio <= 60.0

    fence = Image.new("RGB", (1024, 640), color=(90, 110, 100))
    d_f = ImageDraw.Draw(fence)
    for x in range(120, 900, 32):
        d_f.line([(x, 0), (x, 640)], fill=(175, 185, 175), width=4)
    p_f = tmp_path / "fence_control.jpg"
    fence.filter(ImageFilter.GaussianBlur(radius=0.8)).save(p_f, quality=95)
    it_f = analyze_single_photo(p_f, cache_dir, SharpnessPreset.STANDAR)
    assert it_f.category not in BURAM_CATEGORIES
    assert it_f.metrics.sharpness_ratio <= 60.0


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


def test_all_gates_pass_is_bagus() -> None:
    category, reason = classify_technical_quality(_metrics(), SharpnessPreset.STANDAR)
    assert category == Category.BAGUS
    assert "tajam" in reason


def test_reason_names_the_failed_gate() -> None:
    cases = [
        ({"contrast_std": 10.0}, "kontras"),
        ({"width": 1024, "height": 640}, "resolusi"),
        ({"brightness_mean": 20.0}, "pencahayaan"),
        ({"underexposed_ratio": 0.30}, "gelap"),
        ({"overexposed_ratio": 0.30}, "putih"),
        ({"sharpness_ratio": 20.0}, "ketajaman"),
    ]
    for overrides, needle in cases:
        category, reason = classify_technical_quality(
            _metrics(**overrides), SharpnessPreset.STANDAR
        )
        assert category == Category.CUKUP, overrides
        assert needle in reason, (overrides, reason)


def test_buram_reason_includes_threshold() -> None:
    category, reason = classify_technical_quality(
        _metrics(sharpness_ratio=1.0), SharpnessPreset.STANDAR
    )
    assert category == Category.SANGAT_BURAM
    assert "1.0" in reason and "3.0" in reason


def test_non_ratio_thresholds_ignore_preset() -> None:
    standar = _load_thresholds(SharpnessPreset.STANDAR)
    ketat = _load_thresholds(SharpnessPreset.KETAT)
    longgar = _load_thresholds(SharpnessPreset.LONGGAR)

    assert ketat["blur_ratio"] > standar["blur_ratio"] > longgar["blur_ratio"]
    for key in ("good_min_dimension", "good_contrast", "good_clipped_ratio"):
        assert ketat[key] == standar[key] == longgar[key]


def _checkerboard(path: Path, lo: int, hi: int) -> Path:
    size = (1024, 768)
    block = 24
    img = Image.new("RGB", size, (lo, lo, lo))
    draw = ImageDraw.Draw(img)
    for y in range(0, size[1], block):
        for x in range(0, size[0], block):
            if (x // block + y // block) % 2 == 0:
                draw.rectangle([x, y, x + block - 1, y + block - 1], fill=(hi, hi, hi))
    img.save(path)
    return path


def test_low_contrast_sharp_image_is_bagus(tmp_path: Path) -> None:
    """Ambang kontras lama (35) menolak foto tajam berkontras 25; sekarang tidak."""
    p = _checkerboard(tmp_path / "kontras25.png", 100, 150)
    item = analyze_single_photo(p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.metrics.contrast_std >= 20.0
    assert item.category == Category.BAGUS


def test_nearly_flat_image_is_cukup(tmp_path: Path) -> None:
    p = _checkerboard(tmp_path / "kontras3.png", 122, 128)
    item = analyze_single_photo(p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.category == Category.CUKUP
    assert "kontras" in item.reason


def test_face_rescue_api_removed() -> None:
    """Face rescue dihapus: tidak ada API deteksi/rescue yang tersisa."""
    assert not hasattr(analyzer, "_face_rescue_ratio")
    assert not hasattr(analyzer, "_get_face_cascade")
    assert not hasattr(analyzer, "FACE_MIN_HF_ENERGY")
    assert not hasattr(analyzer, "FACE_RESCUE_FACTOR")


def test_soft_portrait_stays_buram(tmp_path: Path) -> None:
    """Potret bokeh tanpa rescue: subjek tajam 1,4% frame tetap dinilai dari global."""
    rng = np.random.default_rng(0)
    h, w = 768, 1024
    bg = rng.normal(128, 45, (h, w, 3)).clip(0, 255).astype(np.uint8)
    canvas = Image.fromarray(bg).filter(ImageFilter.GaussianBlur(8))
    patch = rng.normal(128, 2.0, (90, 120, 3)).clip(0, 255).astype(np.uint8)
    canvas.paste(Image.fromarray(patch), ((w - 120) // 2, (h - 90) // 2))
    p = tmp_path / "potret_latar_buram.png"
    canvas.save(p)

    item = analyze_single_photo(p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.category in BURAM_CATEGORIES
    assert item.metrics.analysis_width > 0


def test_measure_sharpness_signature_has_denoise_mad() -> None:
    import inspect
    from core.analyzer import _measure_sharpness

    params = inspect.signature(_measure_sharpness).parameters
    assert "denoise_mad" in params


def test_low_ratio_image_is_not_unreadable(tmp_path: Path, make_image) -> None:
    # Foto dengan rasio <= 25 harus tetap mendapat kategori, bukan Tidak Terbaca.
    src_p = make_image(tmp_path / "base.jpg", size=(1200, 900), sharp=True)
    base = Image.open(src_p)
    for r in (1.5, 3.0):
        p = tmp_path / f"soft_{r}.jpg"
        radius = blur_for_analysis(1200, 900, r)
        base.filter(ImageFilter.GaussianBlur(radius=radius)).save(p, quality=95)
        item = analyze_single_photo(p, tmp_path / ".cache", SharpnessPreset.STANDAR)
        assert item.category != Category.TIDAK_TERBACA
        assert item.metrics.analysis_width > 0
        assert item.metrics.sharpness_ratio > 0.0


def test_no_unexpected_exception_is_logged(tmp_path: Path, make_image, caplog) -> None:
    # Tidak boleh ada "Error tak terduga" saat menganalisis foto biasa.
    src_p = make_image(tmp_path / "base2.jpg", size=(1200, 900), sharp=True)
    p = tmp_path / "soft2.jpg"
    Image.open(src_p).filter(
        ImageFilter.GaussianBlur(radius=blur_for_analysis(1200, 900, 3.0))
    ).save(p, quality=95)
    with caplog.at_level(logging.ERROR):
        analyze_single_photo(p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert not [r for r in caplog.records if "Error tak terduga" in r.getMessage()]


def test_unexpected_error_logged_and_isolated(
    monkeypatch, tmp_path: Path, make_image, caplog
) -> None:
    """Error tak terduga pada 1 file harus di-log penuh namun diisolasi ke TIDAK_TERBACA."""
    p = make_image(tmp_path / "x.jpg", size=(400, 300), sharp=True)

    def boom(*a, **k):
        raise RuntimeError("bug internal")

    monkeypatch.setattr(analyzer, "compute_image_metrics", boom)
    with caplog.at_level(logging.ERROR):
        item = analyze_single_photo(p, tmp_path / ".cache", SharpnessPreset.STANDAR)
    assert item.category == Category.TIDAK_TERBACA
    assert item.excluded is True
    assert any("Error tak terduga" in r.getMessage() for r in caplog.records)


def test_small_380px_defocus_blur_detected(tmp_path: Path) -> None:
    """Foto 380 px asli (bukan thumbnail): tajam -> Cukup, defocus -> Sangat Buram.

    Normalisasi sigma_eff membuat ambang 3.0/5.3 tetap berlaku pada gambar kecil;
    tanpa normalisasi, blur 1.8 px di 380 px bisa lolos sebagai Cukup.
    """
    rng = np.random.default_rng(21)
    arr = rng.normal(128, 35, (380, 380, 3)).clip(0, 255).astype(np.uint8)
    base = Image.fromarray(arr).filter(ImageFilter.GaussianBlur(radius=0.8))
    draw = ImageDraw.Draw(base)
    draw.rectangle([70, 45, 300, 190], outline=(240, 220, 60), width=3)
    draw.line([(35, 20), (340, 220)], fill=(255, 255, 255), width=2)

    sharp_p = tmp_path / "small_sharp.jpg"
    blur_p = tmp_path / "small_blur.jpg"
    base.save(sharp_p, quality=95)
    base.filter(ImageFilter.GaussianBlur(radius=1.8)).save(blur_p, quality=95)

    cache_dir = tmp_path / ".cache"
    sharp_item = analyze_single_photo(sharp_p, cache_dir, SharpnessPreset.STANDAR)
    blur_item = analyze_single_photo(blur_p, cache_dir, SharpnessPreset.STANDAR)

    assert sharp_item.category == Category.CUKUP
    assert blur_item.category == Category.SANGAT_BURAM
    assert blur_item.metrics.sharpness_ratio < sharp_item.metrics.sharpness_ratio


def test_anisotropi_biasa_tidak_mendorong_foto_cukup_ke_buram() -> None:
    """Tugas 4: cabang motion blur dicabut — foto Cukup beranisotropi wajar tetap di Cukup."""
    m = _metrics(sharpness_ratio=7.04, motion_blur_min_ratio=3.08)
    cat, reason = classify_technical_quality(m, SharpnessPreset.STANDAR)
    assert cat is Category.CUKUP
    assert "gerakan kamera" not in reason.lower()
