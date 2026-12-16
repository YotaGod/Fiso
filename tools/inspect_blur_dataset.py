"""Inspect sharpness metrics and candidate motion/scale metrics on dataset/Testing."""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.analyzer import analyze_single_photo, sharpness_ratio
from core.models import SUPPORTED_EXTENSIONS, SharpnessPreset

LABEL_RE = re.compile(r"_([SFM])_(?:JPG|jpg)", re.IGNORECASE)


def _dir_1d_ratios(gray: np.ndarray, sigma: float) -> tuple[float, float]:
    """Return (min_axis_ratio, max_axis_ratio) across X and Y using lf >= 0.02."""
    k_x = np.array([[1.0, -2.0, 1.0]], dtype=np.float64)
    k_y = np.array([[1.0], [-2.0], [1.0]], dtype=np.float64)
    gray_f = gray.astype(np.float64)
    blurred_2d = cv2.GaussianBlur(gray_f, (0, 0), sigma)

    ratios: list[float] = []
    lfs: list[float] = []
    for k in (k_x, k_y):
        lap_1d = cv2.filter2D(gray_f, cv2.CV_64F, k)
        noise_sigma = float(np.median(np.abs(lap_1d))) / 0.6745
        noise_floor = (noise_sigma * noise_sigma) if noise_sigma > 5.0 else 0.0
        hf = max(0.0, float(lap_1d.var()) - noise_floor)
        lf = float(cv2.filter2D(blurred_2d, cv2.CV_64F, k).var())
        lfs.append(lf)
        ratios.append(hf / max(lf, 1e-6))

    if min(lfs) < 0.02:
        return 999.0, 999.0
    return min(ratios), max(ratios)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path, nargs="?", default=Path("dataset/Testing"))
    parser.add_argument("--probe", action="store_true", help="Uji kandidat sigma skala & 1D ratio")
    args = parser.parse_args()

    if not args.target.exists():
        print(f"Folder tidak ditemukan: {args.target}")
        return 1

    groups: dict[str, list[tuple[float, float, float, float, str]]] = defaultdict(list)
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp)
        for p in sorted(args.target.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            m = LABEL_RE.search(p.name)
            grp = m.group(1).upper() if m else "OTHER"
            it = analyze_single_photo(p, cache_dir, SharpnessPreset.STANDAR)

            scaled_ratio = it.metrics.sharpness_ratio
            min_ax, max_ax = 0.0, 0.0
            if args.probe:
                with Image.open(p) as im:
                    if im.format == "JPEG":
                        im.draft("RGB", (2048, 2048))
                    tr = ImageOps.exif_transpose(im)
                    if max(tr.size) > 1024:
                        tr.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                    gray = cv2.cvtColor(np.array(tr.convert("RGB")), cv2.COLOR_RGB2GRAY)
                    sig_eff = max(0.8, 2.0 * max(gray.shape) / 1024.0)
                    scaled_ratio = sharpness_ratio(gray, sigma=sig_eff)
                    min_ax, max_ax = _dir_1d_ratios(gray, sigma=sig_eff)

            groups[grp].append((it.metrics.sharpness_ratio, scaled_ratio, min_ax, max_ax, it.category.value))

    for grp in ("S", "F", "M", "OTHER"):
        rows = groups.get(grp, [])
        if not rows:
            continue
        ratios = np.array([r[0] for r in rows], dtype=np.float64)
        buram_cnt = sum(1 for r in rows if r[4] == "Buram (Blur)")
        cukup_cnt = sum(1 for r in rows if r[4] == "Cukup")
        bagus_cnt = sum(1 for r in rows if r[4] == "Bagus")
        print(
            f"[{grp}] n={len(rows)} | "
            f"p10={np.percentile(ratios, 10):.2f} p50={np.percentile(ratios, 50):.2f} p90={np.percentile(ratios, 90):.2f} | "
            f"Bagus={bagus_cnt} Cukup={cukup_cnt} Buram={buram_cnt}"
        )
        if args.probe:
            s_ratios = np.array([r[1] for r in rows], dtype=np.float64)
            min_axes = np.array([r[2] for r in rows if r[2] < 900], dtype=np.float64)
            print(
                f"   probe sigma_eff: p10={np.percentile(s_ratios, 10):.2f} "
                f"p50={np.percentile(s_ratios, 50):.2f} p90={np.percentile(s_ratios, 90):.2f} "
                f"(<3.0: {int(np.sum(s_ratios < 3.0))}/{len(rows)}, <5.0: {int(np.sum(s_ratios < 5.0))}/{len(rows)})"
            )
            if len(min_axes) > 0:
                print(
                    f"   probe dir_1d_min: n_valid={len(min_axes)}/{len(rows)} "
                    f"p10={np.percentile(min_axes, 10):.2f} p50={np.percentile(min_axes, 50):.2f} "
                    f"(<3.0: {int(np.sum(min_axes < 3.0))}/{len(rows)})"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
