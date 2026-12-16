"""Data models and enums for Fiso — Pemilah Foto Otomatis."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional


class Category(str, Enum):
    BAGUS = "Bagus"
    CUKUP = "Cukup"
    BURAM = "Buram (Blur)"
    SANGAT_BURAM = "Sangat Buram"
    DUPLIKAT = "Duplikat"
    SCREENSHOT = "Screenshot"
    TIDAK_TERBACA = "Tidak Terbaca"


class SharpnessPreset(str, Enum):
    STANDAR = "Standar"
    KETAT = "Ketat"
    LONGGAR = "Longgar"


class FileActionMode(str, Enum):
    MOVE = "Pindahkan"
    COPY = "Salin"


PRESET_MULTIPLIERS: dict[SharpnessPreset, float] = {
    SharpnessPreset.KETAT: 1.4,
    SharpnessPreset.STANDAR: 1.0,
    SharpnessPreset.LONGGAR: 0.7,
}

# Dua batas ketajaman, diukur pada dua korpus:
#
# 1) 37 foto asli 1024 px (C:\Windows\Web):
#    - foto normal: rasio 10.1 - 449.4
#    - foto + blur 3 px pada skala analisis: rasio 1.1 - 1.6
#    - foto + blur 1.5 px: rasio 2.0 - 4.1
#    Ambang mana pun di 3.0-10.0 tidak mengubah hasil korpus (12/20/5).
#
# 2) 1.050 foto berlabel 380 px (dataset/Testing, triplet _F/_M/_S):
#    - F (paling buram): median 2.32
#    - M (buram sedang): median 4.05
#    - S (tajam)       : median 7.37
#    Titik pisah terbaik: F<->M di 3.0, M<->S di 5.3 (cocok 82.4% dari 1.050).
#    Rasio 380 px dinormalisasi oleh sigma_eff di compute_image_metrics supaya
#    skala ini sebanding dengan 1024 px (tanpa normalisasi, 72.3%).
#
# good_contrast 20 (dulu hardcode 35) hanya untuk menolak foto yang benar-benar
# datar. Pada 37 foto asli, kontras terendah adalah 17.5, dan ambang 35 menolak
# 10 foto termasuk foto paling tajam (rasio 127, kontras 34.1).
BASE_THRESHOLDS: dict[str, float] = {
    "sangat_buram_ratio": 3.0,
    "blur_ratio": 5.3,
    "good_ratio": 30.0,
    "good_min_dimension": 720.0,
    "good_brightness_min": 45.0,
    "good_brightness_max": 215.0,
    "good_clipped_ratio": 0.20,
    "good_contrast": 20.0,
}

# Hanya ambang rasio yang ikut diskalakan oleh preset ketat/longgar.
RATIO_THRESHOLD_KEYS: tuple[str, ...] = (
    "sangat_buram_ratio",
    "blur_ratio",
    "good_ratio",
)


SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tiff",
    ".tif",
    ".heic",
    ".heif",
    ".jfif",
    ".avif",
})

# Format RAW kamera populer & sidecar metadata (Lightroom / Capture One / Camera Raw)
RAW_EXTENSIONS: frozenset[str] = frozenset({
    ".cr2",
    ".cr3",
    ".nef",
    ".nrw",
    ".arw",
    ".srf",
    ".sr2",
    ".raf",
    ".orf",
    ".rw2",
    ".pef",
    ".dng",
    ".erf",
    ".3fr",
    ".fff",
    ".iiq",
    ".gpr",
})

SIDECAR_EXTENSIONS: frozenset[str] = frozenset({
    ".xmp",
})

RAW_AND_SIDECAR_EXTENSIONS: frozenset[str] = RAW_EXTENSIONS | SIDECAR_EXTENSIONS


@dataclass
class ScanConfig:
    source_dir: Path
    output_dir: Path
    enabled_categories: set[Category] = field(
        default_factory=lambda: set(Category)
    )
    sharpness_preset: SharpnessPreset = SharpnessPreset.STANDAR
    action_mode: FileActionMode = FileActionMode.COPY
    duplicate_hamming_threshold: int = 6
    burst_time_window_sec: float = 5.0
    include_raw_sidecars: bool = True
    group_by_date: bool = False


@dataclass
class PhotoMetrics:
    width: int = 0
    height: int = 0
    analysis_width: int = 0
    analysis_height: int = 0
    laplacian_var: float = 0.0
    sharpness_ratio: float = 0.0
    motion_blur_min_ratio: Optional[float] = None
    tenengrad: float = 0.0
    brightness_mean: float = 0.0
    contrast_std: float = 0.0
    underexposed_ratio: float = 0.0
    overexposed_ratio: float = 0.0
    is_screenshot: bool = False
    has_camera_exif: bool = False
    exif_timestamp: Optional[float] = None
    phash: Optional[str] = None
    dhash: Optional[str] = None


@dataclass
class PhotoItem:
    path: Path
    category: Category
    reason: str
    metrics: PhotoMetrics = field(default_factory=PhotoMetrics)
    thumbnail_path: Optional[Path] = None
    excluded: bool = False
    duplicate_of: Optional[Path] = None
    companion_files: list[Path] = field(default_factory=list)
