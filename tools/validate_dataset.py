"""Validasi dataset berlabel sebelum kalibrasi: minimal 20 foto/kelas, bebas duplikat antar-kelas, dan bebas file rusak."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import imagehash
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.models import SUPPORTED_EXTENSIONS

REQUIRED_CLASSES = ("bagus", "cukup", "buram")
MIN_PER_CLASS = 20


def validate_dataset(dataset_dir: Path, min_per_class: int = MIN_PER_CLASS) -> tuple[bool, list[str]]:
    errors: list[str] = []
    seen_hashes: dict[str, tuple[str, Path]] = {}

    for cls_name in REQUIRED_CLASSES:
        cls_dir = dataset_dir / cls_name
        if not cls_dir.exists() or not cls_dir.is_dir():
            errors.append(f"Folder kelas '{cls_name}' tidak ditemukan.")
            continue

        files = [
            p for p in cls_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        ]
        if len(files) < min_per_class:
            errors.append(f"Kelas '{cls_name}' hanya memiliki {len(files)} foto (minimal {min_per_class}).")

        for p in files:
            try:
                with Image.open(p) as img:
                    img.verify()
                with Image.open(p) as img2:
                    ph = str(imagehash.phash(img2.convert("RGB")))
                if ph in seen_hashes:
                    prev_cls, prev_path = seen_hashes[ph]
                    if prev_cls != cls_name:
                        errors.append(
                            f"Duplikat antar-kelas terdeteksi: {p} ({cls_name}) == {prev_path} ({prev_cls})"
                        )
                else:
                    seen_hashes[ph] = (cls_name, p)
            except Exception as exc:
                errors.append(f"Gambar rusak '{p}': {exc}")

    return len(errors) == 0, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validasi dataset berlabel.")
    parser.add_argument("dataset", type=Path, default=Path("data_berlabel"), nargs="?")
    parser.add_argument("--min-per-class", type=int, default=MIN_PER_CLASS)
    args = parser.parse_args()

    ok, errors = validate_dataset(args.dataset, min_per_class=args.min_per_class)
    if ok:
        print("Dataset valid dan siap untuk kalibrasi.")
        return 0
    for err in errors:
        print(f"[GAGAL] {err}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
