"""Evaluasi empat tingkat kualitas terhadap triplet berlabel `_F` / `_M` / `_S`.

Dataset/Testing berisi 350 adegan x 3 tingkat blur dari adegan yang sama:
  F = paling buram  -> diharapkan "Sangat Buram"
  M = buram sedang  -> diharapkan "Buram"
  S = tajam         -> diharapkan "Cukup" (380 px tidak bisa "Bagus")

Urutan F < M < S terverifikasi pada 350/350 adegan, jadi penamaan file dipakai
sebagai label. Folder `Duplikat 2 (N).jpg` (bahan uji dedup) dilewati.

Contoh:
    python tools/evaluate_levels.py
    python tools/evaluate_levels.py --dataset "dataset\\Testing" --preset Ketat
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.analyzer import analyze_single_photo
from core.models import Category, SharpnessPreset, SUPPORTED_EXTENSIONS

LEVELS = ("F", "M", "S")
EXPECTED: dict[str, Category] = {
    "F": Category.SANGAT_BURAM,
    "M": Category.BURAM,
    "S": Category.CUKUP,
}
LEVEL_RE = re.compile(r"_(F|M|S)_(?:jpg|jpeg|png)\.rf\.", re.IGNORECASE)


def _label(path: Path) -> str | None:
    match = LEVEL_RE.search(path.name)
    return match.group(1).upper() if match else None


def _precision_recall_f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return precision, recall, f1


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluasi tingkat blur F/M/S pada dataset berlabel.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT_DIR / "dataset" / "Testing",
        help="Folder berisi file triplet *_F_*, *_M_*, *_S_*",
    )
    parser.add_argument(
        "--preset",
        choices=[p.value for p in SharpnessPreset],
        default=SharpnessPreset.STANDAR.value,
    )
    parser.add_argument(
        "--csv-out",
        type=Path,
        default=ROOT_DIR / "salah_tingkat_blur.csv",
        help="CSV berisi file yang salah klasifikasi",
    )
    args = parser.parse_args()

    preset = SharpnessPreset(args.preset)
    files = sorted(
        p
        for p in args.dataset.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS and _label(p)
    )
    if not files:
        print(f"Tidak ada file berlabel F/M/S di {args.dataset}")
        return 1

    matrix: dict[tuple[Category, Category], int] = defaultdict(int)
    ratios: dict[str, list[float]] = defaultdict(list)
    wrong: list[dict[str, str]] = []

    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp)
        for idx, path in enumerate(files, start=1):
            label = _label(path)
            assert label is not None
            expected = EXPECTED[label]
            item = analyze_single_photo(path, cache_dir, preset)
            predicted = item.category
            matrix[(expected, predicted)] += 1
            ratios[label].append(item.metrics.sharpness_ratio)
            if predicted is not expected:
                wrong.append(
                    {
                        "path": str(path),
                        "label": label,
                        "expected": expected.value,
                        "predicted": predicted.value,
                        "ratio": f"{item.metrics.sharpness_ratio:.2f}",
                        "reason": item.reason,
                    }
                )
            if idx % 100 == 0:
                print(f"  ... {idx}/{len(files)}", flush=True)

    categories = [Category.SANGAT_BURAM, Category.BURAM, Category.CUKUP]
    extra = sorted(
        {pred for (_, pred) in matrix if pred not in categories},
        key=lambda c: c.value,
    )
    columns = categories + extra

    print(f"\nEvaluasi {len(files)} file berlabel di {args.dataset} (preset {preset.value})")

    header = f"{'label':<6}{'expected':<16}" + "".join(f"{c.value[:14]:>16}" for c in columns)
    print(header)
    print("-" * len(header))
    for level in LEVELS:
        expected = EXPECTED[level]
        cells = "".join(f"{matrix[(expected, c)]:>16d}" for c in columns)
        print(f"{level:<6}{expected.value:<16}{cells}")

    correct = sum(matrix[(c, c)] for c in categories)
    print(f"\nCocok dengan label: {correct}/{len(files)} = {100.0 * correct / len(files):.1f}%")

    print(f"\n{'Kategori':<16}{'Support':>8}{'Precision':>11}{'Recall':>9}{'F1':>8}")
    print("-" * 52)
    for c in categories:
        tp = matrix[(c, c)]
        fp = sum(matrix[(other, c)] for other in categories if other is not c)
        fn = sum(matrix[(c, other)] for other in categories if other is not c)
        support = tp + fn
        precision, recall, f1 = _precision_recall_f1(tp, fp, fn)
        print(f"{c.value:<16}{support:>8}{precision:>11.3f}{recall:>9.3f}{f1:>8.3f}")

    for level in LEVELS:
        vals = sorted(ratios[level])
        if not vals:
            continue
        median = vals[len(vals) // 2]
        print(
            f"  {level}: median rasio {median:6.2f}  min {vals[0]:6.2f}  max {vals[-1]:7.2f}"
        )

    print(f"\nSalah klasifikasi: {len(wrong)} (contoh 10):")
    for row in wrong[:10]:
        print(
            f"  {Path(row['path']).name}: {row['expected']} -> {row['predicted']} "
            f"(rasio {row['ratio']})"
        )

    args.csv_out.write_text("", encoding="utf-8")
    with args.csv_out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["path", "label", "expected", "predicted", "ratio", "reason"])
        writer.writeheader()
        writer.writerows(wrong)
    print(f"\nDaftar lengkap disimpan ke {args.csv_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
