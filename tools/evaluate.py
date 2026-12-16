"""Evaluate the classification pipeline against a labeled dataset folder.

Dua mode dipisah karena keduanya mengukur hal berbeda dan tidak boleh dicampur:
  - technical  : akurasi ketajaman (bagus/cukup/buram) TANPA dedup. Tanpa mode ini,
                 foto blur dari sumber yang sama saling dianggap duplikat sehingga
                 recall kategori Buram selalu 0.
  - duplicates : kemampuan mendeteksi duplikat pada folder duplikat/screenshot.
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

from core.analyzer import _load_thresholds, analyze_single_photo
from core.duplicate_finder import mark_duplicates
from core.models import Category, PhotoItem, SUPPORTED_EXTENSIONS, SharpnessPreset

LABEL_TO_CATEGORY: dict[str, Category] = {
    "bagus": Category.BAGUS,
    "cukup": Category.CUKUP,
    "buram": Category.BURAM,
    "blur": Category.BURAM,
    "sangat buram": Category.SANGAT_BURAM,
    "sangat blur": Category.SANGAT_BURAM,
    "duplikat": Category.DUPLIKAT,
    "screenshot": Category.SCREENSHOT,
    "tidak terbaca": Category.TIDAK_TERBACA,
}

TECHNICAL_LABELS = {
    "bagus",
    "cukup",
    "buram",
    "blur",
    "sangat buram",
    "sangat blur",
    "tidak terbaca",
}
DUPLICATE_LABELS = {"duplikat", "screenshot"}
DUPLICATE_RESULT_CATEGORIES = {Category.DUPLIKAT, Category.SCREENSHOT}

CATEGORIES = list(Category)


def _analyze_dataset(dataset: Path, labels: set[str]) -> tuple[dict[Path, Category], list[PhotoItem]]:
    truth: dict[Path, Category] = {}
    items: list[PhotoItem] = []
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp)
        for sub in dataset.iterdir():
            if not sub.is_dir() or sub.name.lower() not in labels:
                continue
            expected = LABEL_TO_CATEGORY.get(sub.name.lower())
            if expected is None:
                continue
            for p in sub.rglob("*"):
                if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
                    item = analyze_single_photo(p, cache_dir, SharpnessPreset.STANDAR)
                    items.append(item)
                    truth[p] = expected
    return truth, items


def _print_table(matrix: dict[tuple[Category, Category], int], total: int) -> None:
    correct = sum(matrix[(c, c)] for c in CATEGORIES)
    overall_acc = correct / total if total else 0.0
    print(f"\nEvaluasi {total} gambar (Akurasi keseluruhan: {overall_acc:.3f}):")
    print(f"{'Kategori':<24} {'Support':>8} {'Precision':>10} {'Recall':>10} {'F1':>10}")
    print("-" * 66)
    for c in CATEGORIES:
        tp = matrix[(c, c)]
        fp = sum(matrix[(other, c)] for other in CATEGORIES if other != c)
        fn = sum(matrix[(c, other)] for other in CATEGORIES if other != c)
        support = tp + fn
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        print(f"{c.value:<24} {support:>8} {prec:>10.3f} {rec:>10.3f} {f1:>10.3f}")

    def _row(c: Category) -> int:
        return sum(matrix[(c, other)] for other in CATEGORIES)

    def _col(c: Category) -> int:
        return sum(matrix[(other, c)] for other in CATEGORIES)

    cm_cats = [c for c in CATEGORIES if _row(c) or _col(c)]
    if not cm_cats:
        cm_cats = [Category.BAGUS, Category.CUKUP, Category.BURAM]
    print("\nConfusion Matrix (baris=aktual, kolom=prediksi):")
    header = f"{'Aktual / Prediksi':<18}" + "".join(f"{c.value:>14}" for c in cm_cats)
    print(header)
    print("-" * len(header))
    for exp in cm_cats:
        row_str = f"{exp.value:<18}" + "".join(f"{matrix[(exp, pred)]:>14}" for pred in cm_cats)
        print(row_str)


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluasi akurasi Fiso — Pemilah Foto Otomatis.")
    parser.add_argument(
        "dataset",
        type=Path,
        help="Folder dataset berlabel (bagus/, cukup/, buram/, duplikat/, screenshot/)",
    )
    parser.add_argument(
        "--mode",
        choices=("technical", "duplicates"),
        default="technical",
        help="technical: akurasi ketajaman tanpa dedup; duplicates: deteksi duplikat",
    )
    parser.add_argument(
        "--csv-out",
        type=Path,
        default=None,
        help="File CSV output salah klasifikasi (default: misclassified.csv / misclassified_duplikat.csv)",
    )
    args = parser.parse_args()

    if args.csv_out is None:
        name = "misclassified_duplikat.csv" if args.mode == "duplicates" else "misclassified.csv"
        args.csv_out = Path(name)

    if not args.dataset.exists():
        print(f"Folder dataset tidak ditemukan: {args.dataset}")
        return 1

    thresholds = _load_thresholds(SharpnessPreset.STANDAR)
    print(
        f"Ambang aktif (Standar): blur_ratio={thresholds['blur_ratio']:.2f} "
        f"good_ratio={thresholds['good_ratio']:.2f}"
    )

    if args.mode == "technical":
        truth, items = _analyze_dataset(args.dataset, TECHNICAL_LABELS)
        if not items:
            print("Tidak ada gambar yang ditemukan di folder dataset.")
            return 1

        matrix: dict[tuple[Category, Category], int] = defaultdict(int)
        misclassified: list[dict[str, str]] = []
        for it in items:
            exp = truth[it.path]
            pred = it.category
            matrix[(exp, pred)] += 1
            if exp != pred:
                misclassified.append({
                    "path": str(it.path),
                    "expected": exp.value,
                    "predicted": pred.value,
                    "reason": it.reason,
                })
        _print_table(matrix, len(items))
    else:
        truth, items = _analyze_dataset(args.dataset, DUPLICATE_LABELS)
        if not items:
            print("Tidak ada gambar yang ditemukan di folder duplikat/screenshot.")
            return 1

        mark_duplicates(items, hamming_threshold=6, burst_time_window_sec=5.0)
        flagged = [it for it in items if it.category in DUPLICATE_RESULT_CATEGORIES]
        detected = len(flagged)

        # Satu file per grup memang DIPERTAHANKAN sebagai primary oleh
        # mark_duplicates, jadi "8/16 file" bukan ukuran kegagalan. Yang benar
        # adalah menghitung grup: setiap pasangan dup_NNN_a/dup_NNN_b harus
        # menghasilkan minimal satu file terdeteksi.
        groups: dict[str, list[PhotoItem]] = defaultdict(list)
        for it in items:
            match = re.match(r"^(.*)_[ab]$", it.path.stem, re.IGNORECASE)
            key = f"{it.path.parent}|{match.group(1) if match else it.path.stem}"
            groups[key].append(it)
        found_groups = sum(
            1
            for members in groups.values()
            if any(it.category in DUPLICATE_RESULT_CATEGORIES for it in members)
        )
        print(f"\nGrup terdeteksi: {found_groups}/{len(groups)}")
        print(
            f"File ditandai duplikat: {detected}/{len(items)} "
            f"(sisa {len(items) - detected} adalah primary tiap grup, memang dipertahankan)"
        )
        misclassified = [
            {
                "path": str(it.path),
                "expected": truth[it.path].value,
                "predicted": it.category.value,
                "reason": it.reason,
            }
            for members in groups.values()
            if not any(it.category in DUPLICATE_RESULT_CATEGORIES for it in members)
            for it in members
        ]

    good_thr = _load_thresholds(SharpnessPreset.STANDAR)["good_ratio"]
    margin_low = good_thr * 0.8
    margin_high = good_thr * 1.2
    near_margin = [
        it for it in items
        if margin_low <= it.metrics.sharpness_ratio <= margin_high
    ]
    print(
        f"\nMargin +/-20% ambang good_ratio ({margin_low:.1f}..{margin_high:.1f}): "
        f"{len(near_margin)} dari {len(items)} foto (pita tidak stabil tanpa kalibrasi data nyata)."
    )

    with args.csv_out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["path", "expected", "predicted", "reason"])
        writer.writeheader()
        writer.writerows(misclassified)

    print(f"\nSalah klasifikasi / tidak terdeteksi ({len(misclassified)}): disimpan ke {args.csv_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
