"""Fast LSH + exact-hash + SSIM duplicate & burst photo finder with Unicode support."""

from __future__ import annotations

import hashlib
from collections import OrderedDict, defaultdict
from pathlib import Path
from typing import Callable, Optional

import cv2
import imagehash
import numpy as np

from core.models import Category, PhotoItem


def imread_unicode(
    path: Path,
    flags: int = cv2.IMREAD_GRAYSCALE,
) -> tuple[Optional[np.ndarray], Optional[str]]:
    """Read an image from a potentially non-ASCII path using np.fromfile + cv2.imdecode."""
    try:
        buf = np.fromfile(str(path), dtype=np.uint8)
        if buf.size == 0:
            return None, f"File kosong atau tidak dapat dibaca: {path.name}"
        img = cv2.imdecode(buf, flags)
        if img is None:
            return None, f"Gagal mendekode gambar: {path.name}"
        return img, None
    except Exception as exc:
        return None, f"Gagal membaca {path.name}: {exc}"


_CATEGORY_PRIORITY: dict[Category, int] = {
    Category.BAGUS: 6,
    Category.CUKUP: 5,
    Category.BURAM: 4,
    Category.SANGAT_BURAM: 3,
    Category.SCREENSHOT: 2,
    Category.DUPLIKAT: 1,
    Category.TIDAK_TERBACA: 0,
}


def _quality_rank(item: PhotoItem) -> tuple[int, int, float]:
    """Higher tuple means better representative photo to keep (category, pixels, sharpness)."""
    cat_prio = _CATEGORY_PRIORITY.get(item.category, 0)
    pixels = item.metrics.width * item.metrics.height
    sharpness = item.metrics.laplacian_var
    return (cat_prio, pixels, sharpness)


def _aspect_ratio(item: PhotoItem) -> float:
    if item.metrics.height <= 0:
        return 0.0
    return item.metrics.width / float(item.metrics.height)


def _aspect_compatible(item1: PhotoItem, item2: PhotoItem, max_diff: float = 0.02) -> bool:
    r1 = _aspect_ratio(item1)
    r2 = _aspect_ratio(item2)
    if r1 <= 0.0 or r2 <= 0.0:
        return True
    return abs(r1 - r2) / max(r1, r2) < max_diff


def _load_gray_128(item: PhotoItem) -> tuple[Optional[np.ndarray], Optional[str]]:
    """Load a center-cropped square 128x128 grayscale image."""
    target: Path = (
        item.thumbnail_path
        if (item.thumbnail_path and item.thumbnail_path.exists())
        else item.path
    )
    img, err = imread_unicode(target, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None, err

    h, w = img.shape[:2]
    side = min(h, w)
    if side <= 0:
        return None, f"Dimensi tidak valid: {target.name}"
    y0 = (h - side) // 2
    x0 = (w - side) // 2
    square = img[y0 : y0 + side, x0 : x0 + side]
    resized = cv2.resize(square, (128, 128), interpolation=cv2.INTER_AREA)
    return resized.astype(np.uint8), None


def _compute_ssim(img1: np.ndarray, img2: np.ndarray) -> float:
    """Compute Structural Similarity Index (SSIM) between two 128x128 float64 images."""
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2

    mu1 = cv2.GaussianBlur(img1, (11, 11), 1.5)
    mu2 = cv2.GaussianBlur(img2, (11, 11), 1.5)

    mu1_sq = mu1 * mu1
    mu2_sq = mu2 * mu2
    mu1_mu2 = mu1 * mu2

    sigma1_sq = cv2.GaussianBlur(img1 * img1, (11, 11), 1.5) - mu1_sq
    sigma2_sq = cv2.GaussianBlur(img2 * img2, (11, 11), 1.5) - mu2_sq
    sigma12 = cv2.GaussianBlur(img1 * img2, (11, 11), 1.5) - mu1_mu2

    numerator = (2 * mu1_mu2 + c1) * (2 * sigma12 + c2)
    denominator = (mu1_sq + mu2_sq + c1) * (sigma1_sq + sigma2_sq + c2)
    ssim_map = numerator / np.maximum(denominator, 1e-12)
    return float(np.mean(ssim_map))


def _file_sha256(path: Path) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def _lsh_bands(hex_str: str) -> list[tuple[int, str]]:
    """Split a 16-char (64-bit) hex hash into 8 bands of 8 bits (2 hex chars each).

    Mathematical guarantee: LSH with B=8 bands guarantees 100% recall for all pairs
    with Hamming distance <= B - 1 = 7, and ~99.5% recall at distance 8.
    """
    padded = hex_str.ljust(16, "0")[:16]
    return [(i, padded[i * 2 : (i + 1) * 2]) for i in range(8)]


def mark_duplicates(
    items: list[PhotoItem],
    hamming_threshold: int = 4,
    burst_hamming_threshold: int = 8,
    burst_time_window_sec: float = 5.0,
    ssim_threshold: float = 0.88,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> list[PhotoItem]:
    """Group exact, near-duplicate, and burst photos using sha256 + LSH + SSIM."""
    candidates = [
        it for it in items
        if it.metrics.phash and it.metrics.dhash
    ]
    candidates.sort(key=_quality_rank, reverse=True)
    total = len(candidates)

    # Fast path: exact duplicates by (file_size, sha256)
    size_groups: dict[int, list[PhotoItem]] = defaultdict(list)
    for it in candidates:
        try:
            if it.path.exists():
                size_groups[it.path.stat().st_size].append(it)
        except OSError:
            continue

    exact_seen: dict[tuple[int, str], PhotoItem] = {}
    exact_dups: set[int] = set()
    for sz, group in size_groups.items():
        if len(group) < 2:
            continue
        for it in group:
            digest = _file_sha256(it.path)
            if digest is None:
                continue
            key = (sz, digest)
            if key in exact_seen:
                primary = exact_seen[key]
                it.duplicate_of = primary.path
                it.category = Category.DUPLIKAT
                it.reason = f"Salinan identik dari {primary.path.name}"
                exact_dups.add(id(it))
            else:
                exact_seen[key] = it

    # LSH buckets for remaining items
    phash_buckets: dict[tuple[int, str], list[int]] = defaultdict(list)
    dhash_buckets: dict[tuple[int, str], list[int]] = defaultdict(list)
    kept: list[tuple[PhotoItem, imagehash.ImageHash, imagehash.ImageHash]] = []
    gray_cache: OrderedDict[int, Optional[np.ndarray]] = OrderedDict()
    gray_cache_max = 512

    def _get_gray(target_item: PhotoItem) -> Optional[np.ndarray]:
        key = id(target_item)
        if key in gray_cache:
            gray_cache.move_to_end(key)
            return gray_cache[key]
        g, err = _load_gray_128(target_item)
        if err and not target_item.reason:
            target_item.reason = err
        gray_cache[key] = g
        if len(gray_cache) > gray_cache_max:
            gray_cache.popitem(last=False)
        return g

    for step_idx, item in enumerate(candidates, start=1):
        if should_cancel and should_cancel():
            break

        if progress_cb:
            progress_cb(step_idx, total)

        if id(item) in exact_dups:
            continue

        p_hash = imagehash.hex_to_hash(item.metrics.phash)
        d_hash = imagehash.hex_to_hash(item.metrics.dhash)

        # Gather candidate indices sharing at least one 16-bit LSH band
        cand_indices: set[int] = set()
        for b in _lsh_bands(item.metrics.phash):
            cand_indices.update(phash_buckets.get(b, ()))
        for b in _lsh_bands(item.metrics.dhash):
            cand_indices.update(dhash_buckets.get(b, ()))

        matched_primary: Optional[PhotoItem] = None
        is_burst = False

        for k_idx in cand_indices:
            primary, p_ref, d_ref = kept[k_idx]
            if not _aspect_compatible(item, primary):
                continue

            p_dist = p_hash - p_ref
            d_dist = d_hash - d_ref

            is_hash_dup = p_dist <= hamming_threshold or d_dist <= hamming_threshold
            t1 = item.metrics.exif_timestamp
            t2 = primary.metrics.exif_timestamp
            is_burst_candidate = (
                t1 is not None
                and t2 is not None
                and abs(t1 - t2) <= burst_time_window_sec
                and (p_dist <= burst_hamming_threshold or d_dist <= burst_hamming_threshold)
            )

            if not (is_hash_dup or is_burst_candidate):
                continue

            g1 = _get_gray(item)
            g2 = _get_gray(primary)
            if g1 is not None and g2 is not None:
                ssim = _compute_ssim(g1.astype(np.float64), g2.astype(np.float64))
                if ssim >= ssim_threshold:
                    matched_primary = primary
                    is_burst = is_burst_candidate and not is_hash_dup
                    break

        if matched_primary is not None:
            item.duplicate_of = matched_primary.path
            item.category = Category.DUPLIKAT
            label = "Foto beruntun (burst)" if is_burst else "Foto kembar"
            item.reason = f"{label} dari {matched_primary.path.name}"
        else:
            new_idx = len(kept)
            kept.append((item, p_hash, d_hash))
            for b in _lsh_bands(item.metrics.phash):
                phash_buckets[b].append(new_idx)
            for b in _lsh_bands(item.metrics.dhash):
                dhash_buckets[b].append(new_idx)

    return items
