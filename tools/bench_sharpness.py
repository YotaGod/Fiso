"""Benchmark ketajaman tanpa GUI untuk memverifikasi kasus sulit (blur, noise, motion blur, upscale)."""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFilter

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.analyzer import analyze_single_photo
from core.models import SUPPORTED_EXTENSIONS, SharpnessPreset


def _apply_motion_blur(rgb_np: np.ndarray, ksize: int) -> np.ndarray:
    kernel = np.zeros((ksize, ksize), dtype=np.float32)
    kernel[ksize // 2, :] = 1.0 / ksize
    return cv2.filter2D(rgb_np, -1, kernel)


def _add_gaussian_noise(rgb_np: np.ndarray, sigma: float, rng: np.random.Generator) -> np.ndarray:
    noise = rng.normal(0.0, sigma, size=rgb_np.shape)
    noisy = np.clip(rgb_np.astype(np.float32) + noise, 0, 255)
    return noisy.astype(np.uint8)


def run_benchmark(src_path: Path, out_dir: Path, seed: int = 42) -> list[dict[str, object]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / ".cache"
    rng = np.random.default_rng(seed)

    with Image.open(src_path) as raw_img:
        rgb = raw_img.convert("RGB")
        w, h = rgb.size
        scale_1024 = 1024.0 / max(w, h) if max(w, h) > 1024 else 1.0
        base_w = max(1, int(round(w * scale_1024)))
        base_h = max(1, int(round(h * scale_1024)))
        base_img = rgb.resize((base_w, base_h), Image.Resampling.LANCZOS)

    base_np = np.array(base_img)
    variants: list[tuple[str, Image.Image, int]] = []

    # 1. Gaussian blur 0 / 1.5 / 3 / 6 px pada skala 1024
    for r in (0.0, 1.5, 3.0, 6.0):
        img_v = base_img if r == 0.0 else base_img.filter(ImageFilter.GaussianBlur(radius=r))
        variants.append((f"blur_{r}px", img_v, 95))

    # 2. Noise Gaussian sigma 8 / 16 / 24
    for s in (8, 16, 24):
        variants.append((f"noise_sigma_{s}", Image.fromarray(_add_gaussian_noise(base_np, s, rng)), 95))

    # 3. Kombinasi blur 6px + noise sigma 8
    blur6_np = np.array(base_img.filter(ImageFilter.GaussianBlur(radius=6.0)))
    variants.append(("blur_6px_noise_8", Image.fromarray(_add_gaussian_noise(blur6_np, 8, rng)), 95))

    # 4. Motion blur kernel 5 / 11 / 21 px
    for k in (5, 11, 21):
        variants.append((f"motion_blur_{k}px", Image.fromarray(_apply_motion_blur(base_np, k)), 95))

    # 5. Upscale 4x dari 256 px
    small = base_img.resize((256, max(1, int(256 * base_h / base_w))), Image.Resampling.LANCZOS)
    upscaled = small.resize((small.width * 4, small.height * 4), Image.Resampling.BICUBIC)
    variants.append(("upscale_4x_256px", upscaled, 95))

    # 6. JPEG quality 50 / 85 / 95
    for q in (50, 85, 95):
        variants.append((f"jpeg_q{q}", base_img, q))

    rows: list[dict[str, object]] = []
    for name, img_v, q in variants:
        p = out_dir / f"{name}.jpg"
        img_v.save(p, format="JPEG", quality=q)
        item = analyze_single_photo(p, cache_dir, SharpnessPreset.STANDAR)
        rows.append({
            "kasus": name,
            "rasio": round(item.metrics.sharpness_ratio, 2),
            "laplacian_var": round(item.metrics.laplacian_var, 2),
            "kontras": round(item.metrics.contrast_std, 2),
            "kategori": item.category.value,
            "alasan": item.reason,
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark metrik ketajaman.")
    parser.add_argument("--src", type=Path, required=True, help="File foto atau folder sumber")
    parser.add_argument("--out", type=Path, default=None, help="Folder output sementara")
    parser.add_argument("--seed", type=int, default=42, help="Seed acak untuk noise")
    args = parser.parse_args()

    target = args.src
    if target.is_dir():
        cands = [p for p in target.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS]
        if not cands:
            print("Tidak ada foto ditemukan di folder sumber.")
            return 1
        target = cands[0]

    if args.out is not None:
        rows = run_benchmark(target, args.out, args.seed)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            rows = run_benchmark(target, Path(tmp), args.seed)

    writer = csv.DictWriter(
        sys.stdout,
        fieldnames=["kasus", "rasio", "laplacian_var", "kontras", "kategori", "alasan"],
    )
    writer.writeheader()
    writer.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
