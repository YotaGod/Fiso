"""Regression test against the measured corpus snapshot (tests/data/korpus_snapshot.json)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from core.analyzer import analyze_single_photo
from core.models import SharpnessPreset

SNAPSHOT_PATH = Path(__file__).resolve().parent / "data" / "korpus_snapshot.json"


def test_korpus_matches_snapshot(tmp_path: Path) -> None:
    if not SNAPSHOT_PATH.exists():
        pytest.skip(f"Snapshot belum dibuat: {SNAPSHOT_PATH}")

    data = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    root_dir = Path(data["root"])
    expected_files: dict[str, dict[str, object]] = data.get("files", {})

    if not root_dir.exists():
        pytest.skip(f"Korpus mesin tidak tersedia: {root_dir}")

    existing = [(rel, root_dir / rel, info) for rel, info in expected_files.items() if (root_dir / rel).exists()]
    if len(existing) < 30:
        pytest.skip(f"File korpus ditemukan < 30 ({len(existing)} file) di {root_dir}")

    cache_dir = tmp_path / ".cache"
    mismatches: list[str] = []
    actual_dist: Counter[str] = Counter()
    expected_dist: Counter[str] = Counter()

    for rel, file_path, exp_info in existing:
        exp_ratio = float(exp_info["ratio"])
        exp_cat = str(exp_info["kategori"])
        expected_dist[exp_cat] += 1

        item = analyze_single_photo(file_path, cache_dir, SharpnessPreset.STANDAR)
        act_ratio = item.metrics.sharpness_ratio
        act_cat = item.category.value
        actual_dist[act_cat] += 1

        if exp_ratio > 0:
            diff_pct = abs(act_ratio - exp_ratio) / exp_ratio
        else:
            diff_pct = 0.0 if act_ratio == 0.0 else 1.0

        if diff_pct > 0.20 or act_cat != exp_cat:
            mismatches.append(
                f"{rel}: snapshot={exp_ratio:.2f} ({exp_cat}) vs sekarang={act_ratio:.2f} ({act_cat}), selisih={diff_pct:.1%}"
            )

    assert not mismatches, "Regresi korpus:\n" + "\n".join(mismatches)
    assert dict(actual_dist) == dict(expected_dist)
