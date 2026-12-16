"""Generate deterministic 3-class train/test dataset v2 with manifest.csv."""

from __future__ import annotations

import argparse
import csv
import random
import sys
import tempfile
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image, ImageFilter

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.analyzer import analyze_single_photo
from core.models import SUPPORTED_EXTENSIONS, SharpnessPreset


def _normalize_good_exposure(rgb_np: np.ndarray) -> np.ndarray:
    """Linearly adjust exposure so brightness_mean is ~125 and dark pixels <= 3%."""
    arr = rgb_np.astype(np.float32)
    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    mean_b = float(np.mean(gray))
    if mean_b < 1.0:
        arr = np.clip(arr + 115.0, 0, 255)
        return arr.astype(np.uint8)

    if not (100.0 <= mean_b <= 150.0):
        scale = 125.0 / mean_b
        arr = np.clip(arr * scale, 0, 255)

    gray2 = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    dark_ratio = float(np.mean(gray2 < 15.0))
    if dark_ratio > 0.03:
        # Lift shadows slightly while keeping highlights clipped <= 255
        arr = np.clip(arr * 0.85 + 22.0, 0, 255)

    return arr.astype(np.uint8)


def _make_dark_variant(rgb_np: np.ndarray) -> np.ndarray:
    """Scale brightness ~0.42 so brightness_mean is ~55..80 and dark ratio is 5%..15%."""
    norm = _normalize_good_exposure(rgb_np).astype(np.float32)
    best = np.clip(norm * 0.42, 0, 255)
    for factor in (0.42, 0.48, 0.54, 0.36):
        cand = np.clip(norm * factor, 0, 255)
        g = 0.299 * cand[:, :, 0] + 0.587 * cand[:, :, 1] + 0.114 * cand[:, :, 2]
        m = float(np.mean(g))
        dr = float(np.mean(g < 15.0))
        if 55.0 <= m <= 80.0 and 0.05 <= dr <= 0.15:
            best = cand
            break
    return best.astype(np.uint8)


def _generate_crops(img: Image.Image, target_count: int = 3) -> list[tuple[str, Image.Image]]:
    """Generate deterministic crops with min(width, height) >= 720 px."""
    w, h = img.size
    if min(w, h) < 720:
        return []

    cw = max(720, int(round(w * 0.78)))
    ch = max(720, int(round(h * 0.78)))
    cw = min(w, cw)
    ch = min(h, ch)

    boxes = [
        ("tengah", ((w - cw) // 2, (h - ch) // 2, (w - cw) // 2 + cw, (h - ch) // 2 + ch)),
        ("kiri_atas", (0, 0, cw, ch)),
        ("kanan_bawah", (w - cw, h - ch, w, h)),
    ]
    if target_count > 3:
        cw85 = min(w, max(720, int(round(w * 0.85))))
        ch85 = min(h, max(720, int(round(h * 0.85))))
        cw90 = min(w, max(720, int(round(w * 0.90))))
        ch90 = min(h, max(720, int(round(h * 0.90))))
        boxes.extend([
            ("crop85_tengah", ((w - cw85) // 2, (h - ch85) // 2, (w - cw85) // 2 + cw85, (h - ch85) // 2 + ch85)),
            ("kanan_atas", (w - cw, 0, w, ch)),
            ("kiri_bawah", (0, h - ch, cw, ch)),
            ("crop90_tengah", ((w - cw90) // 2, (h - ch90) // 2, (w - cw90) // 2 + cw90, (h - ch90) // 2 + ch90)),
            ("crop85_kiri", (0, (h - ch85) // 2, cw85, (h - ch85) // 2 + ch85)),
            ("crop85_kanan", (w - cw85, (h - ch85) // 2, w, (h - ch85) // 2 + ch85)),
        ])

    crops: list[tuple[str, Image.Image]] = []
    for name, box in boxes[:target_count]:
        crops.append((name, img.crop(box)))
    return crops


def _split_into_three(items: list[Path]) -> dict[str, list[Path]]:
    buckets: dict[str, list[Path]] = {"bagus": [], "cukup": [], "buram": []}
    order = ("bagus", "cukup", "buram")
    for idx, p in enumerate(items):
        buckets[order[idx % 3]].append(p)
    return buckets


def main() -> int:
    parser = argparse.ArgumentParser(description="Buat dataset 3 kelas v2 (train/test + manifest.csv).")
    parser.add_argument(
        "--src",
        type=Path,
        default=Path(r"C:\Windows\Web"),
        help="Folder sumber foto (default: C:\\Windows\\Web)",
    )
    parser.add_argument("--out", type=Path, default=Path("dataset"), help="Folder output dataset")
    parser.add_argument("--limit", type=int, default=0, help="Maksimal foto sumber (0 = semua)")
    parser.add_argument("--seed", type=int, default=42, help="Seed acak deterministik")
    args = parser.parse_args()

    if not args.src.exists():
        print(f"Folder sumber tidak ditemukan: {args.src}")
        return 1

    all_sources = sorted(
        p for p in args.src.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if args.limit > 0:
        all_sources = all_sources[: args.limit]

    if not all_sources:
        print("Tidak ada foto ditemukan di folder sumber.")
        return 1

    rng = random.Random(args.seed)
    raw_eligible: list[tuple[int, Path, imagehash.ImageHash]] = []
    manifest_rows: list[dict[str, str]] = []

    with tempfile.TemporaryDirectory() as tmp_chk:
        chk_cache = Path(tmp_chk)
        for p in all_sources:
            try:
                with Image.open(p) as img:
                    w, h = img.size
                    ph = imagehash.phash(img.convert("RGB"))
                if min(w, h) < 720:
                    manifest_rows.append({
                        "path": "",
                        "kelas": "skipped",
                        "split": "none",
                        "sumber": str(p),
                        "variant": "none",
                        "catatan": f"resolusi {w}x{h} < 720px",
                    })
                    continue
                chk_item = analyze_single_photo(p, chk_cache, SharpnessPreset.STANDAR)
                if chk_item.metrics.sharpness_ratio < 5.0:
                    manifest_rows.append({
                        "path": "",
                        "kelas": "skipped",
                        "split": "none",
                        "sumber": str(p),
                        "variant": "none",
                        "catatan": f"sumber buram/datar bawaan (rasio {chk_item.metrics.sharpness_ratio:.2f})",
                    })
                    continue
                raw_eligible.append((w * h, p, ph))
            except Exception as exc:
                manifest_rows.append({
                    "path": "",
                    "kelas": "skipped",
                    "split": "none",
                    "sumber": str(p),
                    "variant": "none",
                    "catatan": f"gagal baca: {exc}",
                })

    # Deduplikasi sumber berdasarkan phash agar wallpaper kembar tidak masuk dua kelas berbeda
    raw_eligible.sort(key=lambda x: x[0], reverse=True)
    eligible: list[Path] = []
    kept_hashes: list[imagehash.ImageHash] = []
    for _, p, ph in raw_eligible:
        if any((ph - ref) <= 6 for ref in kept_hashes):
            manifest_rows.append({
                "path": "",
                "kelas": "skipped",
                "split": "none",
                "sumber": str(p),
                "variant": "none",
                "catatan": "duplikat sumber (phash <= 6)",
            })
            continue
        kept_hashes.append(ph)
        eligible.append(p)

    rng.shuffle(eligible)
    split_idx = max(3, int(round(len(eligible) * 0.6)))
    train_sources = eligible[:split_idx]
    test_sources = eligible[split_idx:]

    for split_name in ("train", "test"):
        for cls_name in ("bagus", "cukup", "buram"):
            (args.out / split_name / cls_name).mkdir(parents=True, exist_ok=True)
    dup_dir = args.out / "duplikat"
    dup_dir.mkdir(parents=True, exist_ok=True)

    cukup_toggle = 0
    for split_name, split_srcs, min_per_cls in (("train", train_sources, 20), ("test", test_sources, 20)):
        buckets = _split_into_three(split_srcs)
        for cls_name, cls_srcs in buckets.items():
            if not cls_srcs:
                continue
            crops_needed = max(3, (min_per_cls + len(cls_srcs) - 1) // len(cls_srcs))
            if cls_name == "buram":
                # 2 blur radii per crop -> ceil(min_per_cls / (2 * len(cls_srcs)))
                crops_needed = max(2, (min_per_cls + 2 * len(cls_srcs) - 1) // (2 * len(cls_srcs)))

            for src_idx, src_path in enumerate(cls_srcs):
                with Image.open(src_path) as raw_img:
                    rgb = raw_img.convert("RGB")
                crops = _generate_crops(rgb, target_count=crops_needed)
                for var_name, crop_img in crops:
                    if cls_name == "bagus":
                        out_img = Image.fromarray(_normalize_good_exposure(np.array(crop_img)))
                        out_path = args.out / split_name / cls_name / f"{split_name}_bagus_{src_idx:03d}_{var_name}.jpg"
                        out_img.save(out_path, format="JPEG", quality=95)
                        manifest_rows.append({
                            "path": out_path.as_posix(),
                            "kelas": "bagus",
                            "split": split_name,
                            "sumber": str(src_path),
                            "variant": var_name,
                            "catatan": "eksposur normal",
                        })
                    elif cls_name == "cukup":
                        norm_np = _normalize_good_exposure(np.array(crop_img))
                        if cukup_toggle % 2 == 0:
                            radius = 1.5 * max(crop_img.size) / 1024.0
                            out_img = Image.fromarray(norm_np).filter(ImageFilter.GaussianBlur(radius=radius))
                            variant_tag = f"{var_name}_cukup-blur"
                            note = "blur 1.5px @1024"
                        else:
                            out_img = Image.fromarray(_make_dark_variant(norm_np))
                            variant_tag = f"{var_name}_cukup-gelap"
                            note = "gelap ~0.42x"
                        cukup_toggle += 1
                        out_path = args.out / split_name / cls_name / f"{split_name}_cukup_{src_idx:03d}_{variant_tag}.jpg"
                        out_img.save(out_path, format="JPEG", quality=95)
                        manifest_rows.append({
                            "path": out_path.as_posix(),
                            "kelas": "cukup",
                            "split": split_name,
                            "sumber": str(src_path),
                            "variant": variant_tag,
                            "catatan": note,
                        })
                    else:
                        for r_scale in (3.0, 6.0):
                            radius = r_scale * max(crop_img.size) / 1024.0
                            out_img = crop_img.filter(ImageFilter.GaussianBlur(radius=radius))
                            out_path = args.out / split_name / cls_name / f"{split_name}_buram_{src_idx:03d}_{var_name}_r{int(r_scale)}.jpg"
                            out_img.save(out_path, format="JPEG", quality=95)
                            manifest_rows.append({
                                "path": out_path.as_posix(),
                                "kelas": "buram",
                                "split": split_name,
                                "sumber": str(src_path),
                                "variant": f"{var_name}_r{int(r_scale)}",
                                "catatan": f"blur {int(r_scale)}px @1024",
                            })

    # Duplikat level atas (8 pasang)
    for idx, src_path in enumerate(eligible[:8]):
        try:
            with Image.open(src_path) as raw_img:
                rgb = raw_img.convert("RGB")
                p_a = dup_dir / f"dup_{idx:03d}_a.jpg"
                p_b = dup_dir / f"dup_{idx:03d}_b.jpg"
                rgb.save(p_a, format="JPEG", quality=95)
                w, h = rgb.size
                rgb.resize((max(1, w // 2), max(1, h // 2)), Image.Resampling.LANCZOS).save(
                    p_b, format="JPEG", quality=90
                )
        except Exception:
            continue

    manifest_path = args.out / "manifest.csv"
    with manifest_path.open("w", newline="", encoding="utf-8") as mf:
        writer = csv.DictWriter(
            mf, fieldnames=["path", "kelas", "split", "sumber", "variant", "catatan"]
        )
        writer.writeheader()
        writer.writerows(manifest_rows)

    print(f"Dataset v2 selesai di {args.out}: {len(manifest_rows)} baris manifest.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
