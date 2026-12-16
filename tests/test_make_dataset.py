"""Unit tests for tools.make_dataset v2 invariants (3 classes, split isolation, manifest)."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from tools.make_dataset import main as make_dataset_main
from tools.validate_dataset import validate_dataset


def test_make_dataset_v2_splits_and_manifest(
    tmp_path: Path, monkeypatch
) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "dataset"
    src_dir.mkdir(parents=True, exist_ok=True)

    # Buat 18 sumber gambar unik (>= 1200x900) dengan pHash berbeda
    for i in range(18):
        rng = np.random.default_rng(100 + i)
        arr = rng.normal(128, 40, (900, 1200, 3)).clip(0, 255).astype(np.uint8)
        img = Image.fromarray(arr)
        draw = ImageDraw.Draw(img)
        x0 = 80 + (i * 45) % 600
        y0 = 80 + (i * 35) % 400
        draw.rectangle([x0, y0, x0 + 300, y0 + 220], fill=(20 + i * 10, 200 - i * 8, 90))
        img.save(src_dir / f"wall_{i:02d}.jpg", format="JPEG", quality=95)

    monkeypatch.setattr(
        sys,
        "argv",
        ["make_dataset.py", "--src", str(src_dir), "--out", str(out_dir), "--seed", "42"],
    )
    rc = make_dataset_main()
    assert rc == 0

    manifest = out_dir / "manifest.csv"
    assert manifest.exists()
    rows = list(csv.DictReader(manifest.open("r", encoding="utf-8")))
    assert len(rows) >= 60

    # Pastikan satu sumber tidak muncul di dua split atau dua kelas
    source_to_pairs: dict[str, set[tuple[str, str]]] = {}
    variants_cukup = set()
    for r in rows:
        if r["kelas"] == "skipped":
            continue
        source_to_pairs.setdefault(r["sumber"], set()).add((r["split"], r["kelas"]))
        if r["kelas"] == "cukup":
            variants_cukup.add("cukup-blur" if "cukup-blur" in r["variant"] else "cukup-gelap")

    for src, pairs in source_to_pairs.items():
        assert len(pairs) == 1, f"Sumber {src} muncul di lebih dari satu split/kelas: {pairs}"

    assert variants_cukup == {"cukup-blur", "cukup-gelap"}

    ok_train, errs_train = validate_dataset(out_dir / "train")
    assert ok_train, errs_train
