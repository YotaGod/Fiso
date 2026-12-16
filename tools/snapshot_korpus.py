"""Snapshot perilaku korpus (C:\\Windows\\Web) untuk mengunci regresi."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.analyzer import analyze_single_photo
from core.models import BASE_THRESHOLDS, SUPPORTED_EXTENSIONS, SharpnessPreset


def collect_snapshot(root_dir: Path) -> dict[str, object]:
    files_map: dict[str, dict[str, object]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp)
        paths = sorted(
            p for p in root_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        )
        for p in paths:
            rel = p.relative_to(root_dir).as_posix()
            item = analyze_single_photo(p, cache_dir, SharpnessPreset.STANDAR)
            files_map[rel] = {
                "ratio": round(item.metrics.sharpness_ratio, 2),
                "kategori": item.category.value,
            }

    return {
        "catatan": "Snapshot perilaku saat ini, BUKAN ground truth.",
        "root": root_dir.as_posix(),
        "preset": SharpnessPreset.STANDAR.value,
        "files": files_map,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Buat atau ringkas snapshot korpus.")
    parser.add_argument("--root", type=Path, default=Path(r"C:\Windows\Web"), help="Folder korpus")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT_DIR / "tests" / "data" / "korpus_snapshot.json",
        help="Path file snapshot JSON",
    )
    parser.add_argument("--write", action="store_true", help="Tulis snapshot ke disk")
    args = parser.parse_args()

    if not args.root.exists():
        print(f"Folder korpus tidak ditemukan: {args.root}")
        return 1

    payload = collect_snapshot(args.root)
    files_map: dict[str, dict[str, object]] = payload["files"]  # type: ignore[assignment]
    dist = Counter(info["kategori"] for info in files_map.values())

    print(f"Total file: {len(files_map)}")
    print(f"Distribusi: {dict(dist)}")

    blur_thr = BASE_THRESHOLDS["blur_ratio"]
    good_thr = BASE_THRESHOLDS["good_ratio"]
    near_blur = sorted(
        files_map.items(),
        key=lambda kv: abs(float(kv[1]["ratio"]) - blur_thr),
    )[:5]
    near_good = sorted(
        files_map.items(),
        key=lambda kv: abs(float(kv[1]["ratio"]) - good_thr),
    )[:5]

    print(f"\n5 file terdekat dengan blur_ratio ({blur_thr}):")
    for rel, info in near_blur:
        print(f"  {rel}: ratio={info['ratio']} ({info['kategori']})")

    print(f"\n5 file terdekat dengan good_ratio ({good_thr}):")
    for rel, info in near_good:
        print(f"  {rel}: ratio={info['ratio']} ({info['kategori']})")

    if args.write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nSnapshot ditulis ke: {args.out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
