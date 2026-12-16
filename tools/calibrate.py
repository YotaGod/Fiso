"""Calibration tool requiring 3 labeled classes (bagus, cukup, buram)."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.analyzer import _load_base_thresholds, compute_image_metrics, load_pil_image
from core.models import SUPPORTED_EXTENSIONS


def _best_f1_threshold(low_vals: list[float], high_vals: list[float]) -> float:
    """Find threshold t where values < t predict low_vals, maximizing F1."""
    all_vals = sorted(set(low_vals + high_vals))
    if len(all_vals) < 2:
        return float(all_vals[0]) if all_vals else 0.0
    mids = [(all_vals[i] + all_vals[i + 1]) / 2.0 for i in range(len(all_vals) - 1)]
    best_t = mids[0]
    best_f1 = -1.0
    for t in mids:
        tp = sum(1 for v in low_vals if v < t)
        fp = sum(1 for v in high_vals if v < t)
        fn = len(low_vals) - tp
        denom = 2 * tp + fp + fn
        f1 = (2 * tp / denom) if denom > 0 else 0.0
        if f1 > best_f1:
            best_f1 = f1
            best_t = t
    return float(best_t)


def derive_thresholds(
    bagus: list[float],
    cukup: list[float],
    buram: list[float],
    min_samples: int = 20,
) -> tuple[dict[str, Optional[float]], list[str]]:
    """Kembalikan (thresholds, catatan). Nilai None berarti tidak dikalibrasi.

    Menolak menyimpulkan ambang bila salah satu dari 3 kelas kosong atau kurang dari
    `min_samples` sampel. Menempatkan ambang di titik tengah geometris bila kelas terpisah,
    atau memilih ambang F1 optimal di train bila terjadi tumpang tindih.
    """
    notes: list[str] = []
    thresholds: dict[str, Optional[float]] = {"blur_ratio": None, "good_ratio": None}

    missing = [name for name, vals in (("bagus", bagus), ("cukup", cukup), ("buram", buram)) if not vals]
    if missing:
        for name in missing:
            notes.append(
                f"blur_ratio & good_ratio tidak dikalibrasi: kelas '{name}' belum ada (butuh >= {min_samples} foto)."
            )
        return thresholds, notes

    too_small = [
        (name, len(vals))
        for name, vals in (("bagus", bagus), ("cukup", cukup), ("buram", buram))
        if len(vals) < min_samples
    ]
    if too_small:
        for name, cnt in too_small:
            notes.append(f"Kelas '{name}' hanya {cnt} sampel (butuh >= {min_samples}).")
        return thresholds, notes

    max_buram = max(buram)
    min_cukup = min(cukup)
    if max_buram < min_cukup:
        thresholds["blur_ratio"] = round(math.sqrt(max(max_buram, 1e-6) * min_cukup), 4)
    else:
        f1_blur = _best_f1_threshold(buram, cukup + bagus)
        thresholds["blur_ratio"] = round(f1_blur, 4)
        notes.append(
            f"blur_ratio: kelas 'buram' (max={max_buram:.2f}) dan 'cukup' (min={min_cukup:.2f}) tumpang tindih; pakai F1 optimal={f1_blur:.2f}."
        )

    max_cukup = max(cukup)
    min_bagus = min(bagus)
    if max_cukup < min_bagus:
        thresholds["good_ratio"] = round(math.sqrt(max(max_cukup, 1e-6) * min_bagus), 4)
    else:
        f1_good = _best_f1_threshold(cukup, bagus)
        thresholds["good_ratio"] = round(f1_good, 4)
        notes.append(
            f"good_ratio: kelas 'cukup' (max={max_cukup:.2f}) dan 'bagus' (min={min_bagus:.2f}) tumpang tindih; pakai F1 optimal={f1_good:.2f}."
        )

    return thresholds, notes


def _collect_from_folder(folder: Path) -> list[float]:
    rows: list[float] = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
            try:
                img = load_pil_image(p)
                m, _ = compute_image_metrics(img, p)
                rows.append(m.sharpness_ratio)
            except Exception:
                continue
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Kalibrasi ambang batas ketajaman foto (3 kelas).")
    parser.add_argument("--bagus", type=Path, help="Folder berisi foto tajam/bagus")
    parser.add_argument("--cukup", type=Path, help="Folder berisi foto kualitas cukup")
    parser.add_argument("--buram", type=Path, help="Folder berisi foto buram/blur")
    parser.add_argument("--csv", type=Path, help="CSV berlabel (kolom: path,label)")
    parser.add_argument("--show", action="store_true", help="Tampilkan ambang kalibrasi yang aktif")
    parser.add_argument("--force", action="store_true", help="Longgarkan syarat >= 20 sampel (tetap wajib 3 kelas)")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT_DIR / "core" / "calibration.json",
        help="Path output JSON kalibrasi",
    )
    args = parser.parse_args()

    if args.show:
        print(json.dumps(_load_base_thresholds(), indent=2))
        return 0

    good_ratios: list[float] = []
    cukup_ratios: list[float] = []
    blur_ratios: list[float] = []

    if args.csv:
        with args.csv.open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                p = Path(row["path"])
                label = row["label"].strip().lower()
                try:
                    img = load_pil_image(p)
                    m, _ = compute_image_metrics(img, p)
                    if label in ("buram", "blur", "1"):
                        blur_ratios.append(m.sharpness_ratio)
                    elif label in ("cukup", "2"):
                        cukup_ratios.append(m.sharpness_ratio)
                    else:
                        good_ratios.append(m.sharpness_ratio)
                except Exception:
                    continue
    elif args.bagus or args.cukup or args.buram:
        good_ratios = _collect_from_folder(args.bagus) if args.bagus and args.bagus.exists() else []
        cukup_ratios = _collect_from_folder(args.cukup) if args.cukup and args.cukup.exists() else []
        blur_ratios = _collect_from_folder(args.buram) if args.buram and args.buram.exists() else []
    else:
        parser.error("Berikan --bagus/--cukup/--buram, atau --csv.")

    min_samples = 1 if args.force else 20
    th, notes = derive_thresholds(good_ratios, cukup_ratios, blur_ratios, min_samples=min_samples)

    # blur_ratio adalah batas Buram<->Cukup, jadi harus di atas sangat_buram_ratio.
    # Tanpa penjagaan ini, kalibrasi pada data yang seluruhnya buram bisa menulis
    # blur_ratio < 3.0 dan membuat kategori "Buram" kosong.
    sangat_buram = float(_load_base_thresholds().get("sangat_buram_ratio", 3.0))
    if th["blur_ratio"] is not None and th["blur_ratio"] <= sangat_buram:
        notes.append(
            f"blur_ratio hasil kalibrasi ({th['blur_ratio']:.2f}) <= sangat_buram_ratio "
            f"({sangat_buram:.2f}); blur_ratio TIDAK ditulis agar kategori Buram tidak kosong."
        )
        th["blur_ratio"] = None

    print(
        f"Sampel: bagus={len(good_ratios)}, cukup={len(cukup_ratios)}, buram={len(blur_ratios)}"
    )
    if blur_ratios and cukup_ratios:
        print(
            f"Celah buram/cukup: max(buram)={max(blur_ratios):.2f}, min(cukup)={min(cukup_ratios):.2f}, "
            f"separated={max(blur_ratios) < min(cukup_ratios)}"
        )
    if cukup_ratios and good_ratios:
        print(
            f"Celah cukup/bagus: max(cukup)={max(cukup_ratios):.2f}, min(bagus)={min(good_ratios):.2f}, "
            f"separated={max(cukup_ratios) < min(good_ratios)}"
        )
    print(f"Threshold: blur_ratio={th['blur_ratio']}, good_ratio={th['good_ratio']}")

    for note in notes:
        print(f"Catatan: {note}")

    if th["blur_ratio"] is None and th["good_ratio"] is None:
        print("Tidak ada yang bisa dikalibrasi: tidak menulis file calibration.json.")
        return 0

    b_thr = th["blur_ratio"]
    g_thr = th["good_ratio"]
    recalls: dict[str, float] = {}
    if b_thr is not None and blur_ratios:
        recalls["buram"] = round(sum(1 for r in blur_ratios if r < b_thr) / len(blur_ratios), 3)
    if g_thr is not None and good_ratios:
        recalls["bagus"] = round(sum(1 for r in good_ratios if r >= g_thr) / len(good_ratios), 3)
    if b_thr is not None and g_thr is not None and cukup_ratios:
        recalls["cukup"] = round(sum(1 for r in cukup_ratios if b_thr <= r < g_thr) / len(cukup_ratios), 3)

    payload: dict[str, object] = {k: v for k, v in (("blur_ratio", b_thr), ("good_ratio", g_thr)) if v is not None}
    payload.update({
        "samples": {"bagus": len(good_ratios), "cukup": len(cukup_ratios), "buram": len(blur_ratios)},
        "separated": {
            "buram_cukup": bool(blur_ratios and cukup_ratios and max(blur_ratios) < min(cukup_ratios)),
            "cukup_bagus": bool(cukup_ratios and good_ratios and max(cukup_ratios) < min(good_ratios)),
        },
        "recall_in_sample": recalls,
    })
    args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Kalibrasi tersimpan ke {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
