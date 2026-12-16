"""Image quality, EXIF, screenshot, and thumbnail analyzer."""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import re
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import cv2
import imagehash
import numpy as np
from PIL import ExifTags, Image, ImageOps

from core.models import (
    BASE_THRESHOLDS,
    Category,
    PRESET_MULTIPLIERS,
    PhotoItem,
    PhotoMetrics,
    RATIO_THRESHOLD_KEYS,
    SharpnessPreset,
)

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIF_SUPPORTED = True
except ImportError:
    HEIF_SUPPORTED = False


SCREENSHOT_NAME_PATTERN = re.compile(
    r"(?:^|[\s_\-(])(screen[\s_-]*shot|scrn|ss_|cuplikan|tangkapan)",
    re.IGNORECASE,
)

SCREENSHOT_SOFTWARE_KEYWORDS = (
    "screenshot",
    "snip",
    "snagit",
    "greenshot",
    "sharex",
    "lightshot",
)

PHOTO_EDITOR_SOFTWARE_KEYWORDS = (
    "lightroom",
    "photoshop",
    "capture one",
    "darktable",
    "rawtherapee",
    "affinity",
    "dxo",
    "camera raw",
)

# Deteksi screenshot sengaja HANYA memakai sinyal yang kuat (nama file dan EXIF
# Software). Sinyal "PNG + resolusi layar persis" sudah dicoba dan dibuang: ekspor
# foto 4K/1080p tanpa EXIF ikut tertangkap, dan karena aplikasi MEMINDAHKAN file
# ke folder kategori, false positive berarti foto asli masuk "Duplikat &
# Screenshot". Screenshot bernama generik ("image.png") sekarang lolos sebagai
# foto biasa; itu kerugian yang dipilih karena jauh lebih aman daripada memindahkan
# foto asli. Isi gambar tidak dipakai sebagai sinyal karena UI screenshot dan
# wallpaper abstrak sama-sama punya area datar luas (terukur: 53% blok datar untuk
# keduanya), sehingga tidak bisa dibedakan tanpa model terlatih.

EXIF_TAG_NAMES = {v: k for k, v in ExifTags.TAGS.items()}

REF_LONG_EDGE = 1024
# Fotografer memakai kamera 100 MP (Fuji GFX 100, Hasselblad X2D) dan ponsel
# 200 MP (Samsung). Batas bawaan Pillow (~89 MP) membuat foto seperti itu
# dianggap "DecompressionBomb" lalu dibuang sebagai Tidak Terbaca. Batas di sini
# cukup tinggi untuk semua kamera konsumen, tetapi file absurd tetap ditolak.
MAX_SUPPORTED_PIXELS = 220_000_000  # 220 MP
Image.MAX_IMAGE_PIXELS = MAX_SUPPORTED_PIXELS  # Pillow hanya error di atas 2x batas

# Di bawah nilai ini area dianggap datar (tanpa tekstur). Rasio HF/LF pada area
# datar tidak stabil: penyebutnya ~0 sehingga hasilnya bisa meledak (terukur
# 181.769 pada kotak warna polos). Area datar tidak boleh dianggap "tajam".
MIN_LOW_FREQ_ENERGY = 0.05
CALIBRATION_PATH = Path(
    os.environ.get("FISO_CALIBRATION_PATH")
    or os.environ.get("FILT_CALIBRATION_PATH")
    or (Path(__file__).resolve().parent / "calibration.json")
)


def sharpness_ratio(gray: np.ndarray, sigma: float = 2.0, denoise_mad: bool = True) -> float:
    """Rasio energi frekuensi tinggi terhadap frekuensi rendah (HF/LF) tahan noise.

    Dipilih pengurangan noise floor via MAD pada Laplacian (noise_sigma = median(|L|)/0.6745)
    karena pada blur + noise ISO tinggi, energi HF didominasi noise; pengurangan noise_sigma^2
    menurunkan skor blur berisik ke bawah blur_ratio tanpa menurunkan foto tajam bernoise.
    Area datar (LF ~ 0) mengembalikan 0.0 agar rasio tidak meledak karena noise JPEG.
    """
    if gray.size == 0:
        return 0.0
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    noise_floor = 0.0
    if denoise_mad:
        noise_sigma = float(np.median(np.abs(lap))) / 0.6745
        if noise_sigma > 5.0:
            noise_floor = noise_sigma * noise_sigma
    hf = max(0.0, float(lap.var()) - noise_floor)
    lf = float(cv2.Laplacian(cv2.GaussianBlur(gray, (0, 0), sigma), cv2.CV_64F).var())
    if lf < MIN_LOW_FREQ_ENERGY:
        return 0.0
    return float(hf / lf)


def _measure_sharpness(
    gray_region: np.ndarray,
    denoise_mad: bool = True,
    sigma: float = 2.0,
) -> tuple[float, float, float]:
    """Hitung (laplacian_var, tenengrad, sharpness_ratio) pada region grayscale.

    Parameter `denoise_mad=True` mengaktifkan estimasi noise floor MAD agar buram berisik
    tetap terdeteksi buram. Set `denoise_mad=False` hanya bila membandingkan ROI bersih
    tanpa noise sensor.
    """
    if gray_region.size == 0:
        return 0.0, 0.0, 0.0
    lap_var = float(cv2.Laplacian(gray_region, cv2.CV_64F).var())
    gx = cv2.Sobel(gray_region, cv2.CV_64F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_region, cv2.CV_64F, 0, 1, ksize=3)
    tenengrad = float(np.mean(gx * gx + gy * gy))
    ratio = sharpness_ratio(gray_region, sigma=sigma, denoise_mad=denoise_mad)
    return lap_var, tenengrad, ratio


def load_pil_image(path: Path) -> Image.Image:
    """Open an image with Pillow, applying EXIF orientation."""
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    return img


def _clean_exif_str(val: object) -> str:
    """Decode and strip null-terminators/whitespace from raw EXIF tag values."""
    if val is None:
        return ""
    if isinstance(val, bytes):
        text = val.decode("utf-8", errors="ignore")
    else:
        text = str(val)
    return text.replace("\x00", "").strip()


def _parse_offset(offset_str: str) -> Optional[timezone]:
    """Parse EXIF OffsetTimeOriginal like '+07:00', '-05:00', or 'Z'."""
    s = _clean_exif_str(offset_str)
    if not s:
        return None
    if s.upper() == "Z":
        return timezone.utc
    m = re.match(r"^([+-])(\d{2}):?(\d{2})$", s)
    if not m:
        return None
    sign = 1 if m.group(1) == "+" else -1
    hours = int(m.group(2))
    mins = int(m.group(3))
    if hours > 14 or mins > 59:
        return None
    return timezone(sign * timedelta(hours=hours, minutes=mins))


def extract_exif_info(img: Image.Image) -> tuple[bool, Optional[float], Optional[str]]:
    """Return (has_camera_exif, unix_timestamp, software).

    Reads IFD0 and Exif sub-IFD (0x8769) so DateTimeOriginal (36867),
    SubSecTimeOriginal (37521), and DateTimeDigitized (36868) are properly found.
    Strips null bytes common in DSLR/mirrorless EXIF strings. If OffsetTimeOriginal
    (36881) is absent, assumes local system timezone. Never raises exceptions.
    """
    has_camera = False
    timestamp: Optional[float] = None
    software: Optional[str] = None

    try:
        exif = img.getexif()
        if not exif:
            return False, None, None

        sub: dict = {}
        try:
            sub = dict(exif.get_ifd(0x8769))
        except Exception:
            sub = {}

        raw = {**dict(exif), **sub}

        # Make (0x010F) / Model (0x0110) — ignore empty null-padded tags
        make_str = _clean_exif_str(raw.get(0x010F))
        model_str = _clean_exif_str(raw.get(0x0110))
        if make_str or model_str:
            has_camera = True

        # Software (0x0131)
        sw_str = _clean_exif_str(raw.get(0x0131))
        if sw_str:
            software = sw_str

        # Timestamp priority: (dt_tag, subsec_tag, offset_tag)
        dt_str = ""
        subsec_str = ""
        offset_str = ""
        tag_triplets = (
            (36867, 37521, 36881),  # DateTimeOriginal
            (36868, 37522, 36882),  # DateTimeDigitized
            (306, 37520, 36880),    # DateTime
        )
        for dt_tag, ss_tag, off_tag in tag_triplets:
            cand_dt = _clean_exif_str(raw.get(dt_tag))
            if cand_dt:
                dt_str = cand_dt
                subsec_str = _clean_exif_str(raw.get(ss_tag))
                offset_str = _clean_exif_str(raw.get(off_tag)) or _clean_exif_str(raw.get(36881))
                break

        if dt_str:
            tz: Optional[timezone] = _parse_offset(offset_str) if offset_str else None
            subsec_val = 0.0
            digits = re.match(r"^(\d+)", subsec_str)
            if digits:
                d_str = digits.group(1)
                subsec_val = int(d_str) / float(10 ** len(d_str))

            for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                try:
                    dt = datetime.strptime(dt_str[:19], fmt)
                    if tz is not None:
                        dt = dt.replace(tzinfo=tz)
                    timestamp = dt.timestamp() + subsec_val
                    break
                except (ValueError, OSError, OverflowError):
                    continue
    except Exception:
        pass

    return has_camera, timestamp, software


def create_thumbnail(img: Image.Image, src_path: Path, cache_dir: Path, size: int = 240) -> Path:
    """Create and cache a lightweight JPEG thumbnail (atomic, self-healing).

    Tulisan dilakukan ke file sementara lalu ``os.replace`` supaya pemindaian
    yang terhenti tidak meninggalkan JPEG setengah jadi yang dipakai selamanya.
    Thumbnail 0 byte (sisa crash/disk penuh) dibuat ulang.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    stat = src_path.stat()
    key = f"{src_path.resolve()}_{stat.st_mtime_ns}_{stat.st_size}".encode("utf-8")
    digest = hashlib.sha1(key).hexdigest()[:16]
    thumb_path = cache_dir / f"{digest}.jpg"

    if thumb_path.exists() and thumb_path.stat().st_size > 0:
        return thumb_path

    tmp_path = thumb_path.with_name(f"{thumb_path.name}.tmp")
    try:
        thumb = img.convert("RGB")
        thumb.thumbnail((size, size), Image.Resampling.LANCZOS)
        thumb.save(tmp_path, format="JPEG", quality=90, optimize=True)
        os.replace(tmp_path, thumb_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    return thumb_path



def detect_screenshot(
    path: Path,
    width: int,
    height: int,
    has_camera_exif: bool,
    software: Optional[str] = None,
) -> bool:
    """Detect screenshots from strong signals only: filename and EXIF Software.

    `width`, `height`, dan `has_camera_exif` tetap ada supaya signature pemanggil
    tidak berubah, tetapi resolusi layar persis TIDAK dipakai sebagai bukti
    (lihat komentar di blok sinyal screenshot).
    """
    if SCREENSHOT_NAME_PATTERN.search(path.stem):
        return True

    sw_lower = software.lower() if software else ""
    if sw_lower and any(kw in sw_lower for kw in SCREENSHOT_SOFTWARE_KEYWORDS):
        return True

    if has_camera_exif or width <= 0 or height <= 0:
        return False

    if sw_lower and any(kw in sw_lower for kw in PHOTO_EDITOR_SOFTWARE_KEYWORDS):
        return False

    # Screenshot ponsel portrait: PNG tanpa EXIF kamera dengan rasio tinggi/lebar >= 2.0
    if path.suffix.lower() == ".png" and height > width and (height / float(width)) >= 2.0:
        return True

    return False


def compute_image_metrics(
    img: Image.Image,
    path: Path,
    orig_size: Optional[tuple[int, int]] = None,
    exif_info: Optional[tuple[bool, Optional[float], Optional[str]]] = None,
) -> tuple[PhotoMetrics, np.ndarray]:
    """Compute sharpness, exposure, contrast, EXIF, and perceptual hashes on a pre-resized image."""
    rgb_img = img if img.mode == "RGB" else img.convert("RGB")
    cur_w, cur_h = rgb_img.size
    width, height = orig_size if orig_size is not None else (cur_w, cur_h)
    if exif_info is not None:
        has_camera_exif, exif_ts, software = exif_info
    else:
        has_camera_exif, exif_ts, software = extract_exif_info(img)
    is_ss = detect_screenshot(path, width, height, has_camera_exif, software)

    # Perceptual hashes for duplicate/burst detection
    phash_str = str(imagehash.phash(rgb_img))
    dhash_str = str(imagehash.dhash(rgb_img))

    # Downscale only if longest edge > REF_LONG_EDGE (1024px); never upscale smaller images
    if max(cur_w, cur_h) > REF_LONG_EDGE:
        work_img = rgb_img.copy()
        work_img.thumbnail((REF_LONG_EDGE, REF_LONG_EDGE), Image.Resampling.LANCZOS)
        analysis_np = np.array(work_img)
    else:
        analysis_np = np.array(rgb_img)

    gray = cv2.cvtColor(analysis_np, cv2.COLOR_RGB2GRAY)
    gh, gw = gray.shape

    # 1. Ketajaman global: normalkan sigma LF secara proporsional untuk gambar < 1024 px
    #    agar gambar kecil (mis. 380x380) tidak mendapat skor ketajaman terlalu tinggi.
    sigma_eff = max(0.8, 2.0 * max(gh, gw) / float(REF_LONG_EDGE))
    global_lap, global_ten, global_ratio = _measure_sharpness(gray, sigma=sigma_eff)

    # 2. ROI tengah 50%: hanya menyumbang laplacian/tenengrad (dipakai untuk
    #    memilih foto terbaik dalam grup duplikat). Rasio ROI TIDAK dipakai untuk
    #    keputusan karena area datar membuat penyebut LF ~ 0 dan rasio meledak.
    y1, y2 = gh // 4, (3 * gh) // 4
    x1, x2 = gw // 4, (3 * gw) // 4
    center_lap, center_ten, _center_ratio = _measure_sharpness(gray[y1:y2, x1:x2])

    subject_lap, subject_ten = center_lap, center_ten
    final_ratio = global_ratio

    # Face rescue dihapus: ratio ROI kecil tidak stabil (0.0 pada lap 5278;
    # 3.96 pada wajah 1.4% frame) dan tanpa noise-floor wajah buram berisik
    # bisa memberi ratio 370. Potret bokeh dinilai dari rasio global.

    laplacian_var = 0.7 * subject_lap + 0.3 * global_lap
    tenengrad = 0.7 * subject_ten + 0.3 * global_ten

    # 4. Exposure & Contrast from histogram
    brightness_mean = float(np.mean(gray))
    contrast_std = float(np.std(gray))
    total_pixels = float(gray.size) if gray.size > 0 else 1.0
    underexposed_ratio = float(np.sum(gray < 15)) / total_pixels
    overexposed_ratio = float(np.sum(gray > 245)) / total_pixels

    metrics = PhotoMetrics(
        width=width,
        height=height,
        analysis_width=gw,
        analysis_height=gh,
        laplacian_var=laplacian_var,
        sharpness_ratio=final_ratio,
        tenengrad=tenengrad,
        brightness_mean=brightness_mean,
        contrast_std=contrast_std,
        underexposed_ratio=underexposed_ratio,
        overexposed_ratio=overexposed_ratio,
        is_screenshot=is_ss,
        has_camera_exif=has_camera_exif,
        exif_timestamp=exif_ts,
        phash=phash_str,
        dhash=dhash_str,
    )
    return metrics, analysis_np


@functools.lru_cache(maxsize=4)
def _load_base_thresholds_cached(mtime_ns: int) -> dict[str, float]:
    """Load calibrated thresholds keyed by file mtime_ns."""
    base = dict(BASE_THRESHOLDS)
    if mtime_ns > 0 and CALIBRATION_PATH.exists():
        try:
            data = json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
            for k in base:
                if k in data:
                    base[k] = float(data[k])
        except Exception:
            pass
    return base


def _load_base_thresholds() -> dict[str, float]:
    try:
        mtime_ns = CALIBRATION_PATH.stat().st_mtime_ns if CALIBRATION_PATH.exists() else 0
    except OSError:
        mtime_ns = 0
    return dict(_load_base_thresholds_cached(mtime_ns))


def _load_thresholds(preset: SharpnessPreset) -> dict[str, float]:
    base = _load_base_thresholds()
    mult = PRESET_MULTIPLIERS[preset]
    return {
        k: round(v * mult, 4) if k in RATIO_THRESHOLD_KEYS else v
        for k, v in base.items()
    }


def classify_technical_quality(
    metrics: PhotoMetrics,
    preset: SharpnessPreset,
) -> tuple[Category, str]:
    """Classify into Bagus, Cukup, Buram, Sangat Buram, Screenshot, atau Tidak Terbaca.

    Semua gerbang "Bagus" berasal dari ambang yang bisa dikalibrasi dan
    alasannya ditulis ke `reason`, supaya keputusan bisa diaudit pengguna.
    """
    if metrics.is_screenshot:
        return Category.SCREENSHOT, "Tangkapan layar (Screenshot)"

    thresholds = _load_thresholds(preset)
    ratio = metrics.sharpness_ratio

    if ratio < thresholds["sangat_buram_ratio"]:
        pct = (
            (ratio - thresholds["sangat_buram_ratio"])
            / max(thresholds["sangat_buram_ratio"], 1e-6)
        ) * 100.0
        return (
            Category.SANGAT_BURAM,
            f"Sangat buram (ketajaman {ratio:.1f} vs {thresholds['sangat_buram_ratio']:.1f}, {pct:+.0f}%)",
        )

    if ratio < thresholds["blur_ratio"]:
        pct = ((ratio - thresholds["blur_ratio"]) / max(thresholds["blur_ratio"], 1e-6)) * 100.0
        return (
            Category.BURAM,
            f"Foto buram (ketajaman {ratio:.1f} vs {thresholds['blur_ratio']:.1f}, {pct:+.0f}%)",
        )

    notes: list[str] = []
    pct_good = ((ratio - thresholds["good_ratio"]) / max(thresholds["good_ratio"], 1e-6)) * 100.0
    if ratio < thresholds["good_ratio"]:
        notes.append(f"ketajaman {ratio:.1f} vs {thresholds['good_ratio']:.1f} ({pct_good:+.0f}%)")
    min_dim = min(metrics.width, metrics.height)
    min_dim_threshold = thresholds["good_min_dimension"]
    if min_dim < min_dim_threshold:
        notes.append(
            f"resolusi {metrics.width}x{metrics.height} < {min_dim_threshold:.0f} px"
        )
    if not (
        thresholds["good_brightness_min"]
        <= metrics.brightness_mean
        <= thresholds["good_brightness_max"]
    ):
        notes.append(f"pencahayaan rata-rata {metrics.brightness_mean:.0f}/255")
    if metrics.underexposed_ratio > thresholds["good_clipped_ratio"]:
        notes.append(f"{metrics.underexposed_ratio:.0%} piksel gelap total")
    if metrics.overexposed_ratio > thresholds["good_clipped_ratio"]:
        notes.append(f"{metrics.overexposed_ratio:.0%} piksel putih total")
    if metrics.contrast_std < thresholds["good_contrast"]:
        notes.append(f"kontras {metrics.contrast_std:.0f} < {thresholds['good_contrast']:.0f}")

    if not notes:
        return (
            Category.BAGUS,
            f"Foto tajam, terang cukup, dan warna seimbang (skor {ratio:.1f})",
        )

    return (
        Category.CUKUP,
        f"Kualitas standar: {'; '.join(notes)} (skor {ratio:.1f})",
    )


def analyze_single_photo(
    path: Path,
    cache_dir: Path,
    preset: SharpnessPreset,
) -> PhotoItem:
    """Analyze a single photo using staged low-memory decoding, then return PhotoItem."""
    try:
        with warnings.catch_warnings():
            # Batas "bom" ditegakkan sendiri lewat MAX_SUPPORTED_PIXELS. Peringatan
            # Pillow di antara batas itu dan 2x batas bukan alasan membuang foto.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(path) as img:
                orig_w, orig_h = img.size
                pixels = orig_w * orig_h
                if pixels > MAX_SUPPORTED_PIXELS:
                    megapixel = pixels / 1_000_000
                    return PhotoItem(
                        path=path,
                        category=Category.TIDAK_TERBACA,
                        reason=(
                            f"Resolusi {orig_w}x{orig_h} ({megapixel:.0f} MP) melebihi "
                            f"batas aman {MAX_SUPPORTED_PIXELS / 1_000_000:.0f} MP"
                        ),
                        excluded=True,
                    )

                exif_info = extract_exif_info(img)

                # Lebar/tinggi yang dilaporkan harus sesuai orientasi tampilan,
                # bukan dimensi sensor sebelum diputar EXIF.
                try:
                    orientation = int(img.getexif().get(0x0112, 1) or 1)
                except Exception:
                    orientation = 1
                if orientation in (5, 6, 7, 8):
                    orig_w, orig_h = orig_h, orig_w

                if img.format == "JPEG":
                    img.draft("RGB", (2048, 2048))

                transposed = ImageOps.exif_transpose(img)
                if max(transposed.size) > REF_LONG_EDGE:
                    transposed.thumbnail((REF_LONG_EDGE, REF_LONG_EDGE), Image.Resampling.LANCZOS)

                rgb_img = transposed if transposed.mode == "RGB" else transposed.convert("RGB")
                try:
                    thumb_path: Optional[Path] = create_thumbnail(rgb_img, path, cache_dir)
                except OSError:
                    # Cache tidak bisa ditulis (disk penuh/izin): klasifikasi tetap
                    # berjalan, hanya pratinjau yang tidak tersedia.
                    logging.exception("Gagal membuat thumbnail untuk %s", path)
                    thumb_path = None
                metrics, _ = compute_image_metrics(
                    rgb_img,
                    path,
                    orig_size=(orig_w, orig_h),
                    exif_info=exif_info,
                )
                category, reason = classify_technical_quality(metrics, preset)
                return PhotoItem(
                    path=path,
                    category=category,
                    reason=reason,
                    metrics=metrics,
                    thumbnail_path=thumb_path,
                )
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        return PhotoItem(
            path=path,
            category=Category.TIDAK_TERBACA,
            reason=f"Gambar terlalu besar (DecompressionBomb): {str(exc)[:150]}",
            excluded=True,
        )
    except MemoryError:
        return PhotoItem(
            path=path,
            category=Category.TIDAK_TERBACA,
            reason="Memori tidak cukup untuk membaca gambar ini",
            excluded=True,
        )
    except (OSError, Image.UnidentifiedImageError) as exc:
        return PhotoItem(
            path=path,
            category=Category.TIDAK_TERBACA,
            reason=str(exc)[:200],
            excluded=True,
        )
    except Exception as exc:
        # Satu file aneh tidak boleh menghentikan seluruh pemindaian ribuan foto.
        logging.exception("Error tak terduga saat menganalisis %s", path)
        return PhotoItem(
            path=path,
            category=Category.TIDAK_TERBACA,
            reason=f"Gagal menganalisis ({type(exc).__name__}): {str(exc)[:180]}",
            excluded=True,
        )

