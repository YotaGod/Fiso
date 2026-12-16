"""Unit tests for 3-class calibration logic (derive_thresholds)."""

from __future__ import annotations

from tools.calibrate import derive_thresholds


def test_two_class_data_calibrates_nothing() -> None:
    bagus = [14.78, 15.60, 17.60, 34.24, 49.38, 109.81, 120.42] * 3  # 21
    buram = [1.30, 1.45, 1.82] * 7  # 21
    th, notes = derive_thresholds(bagus, [], buram)
    assert th["blur_ratio"] is None
    assert th["good_ratio"] is None
    assert any("cukup" in n for n in notes)


def test_three_classes_place_thresholds_between_classes() -> None:
    bagus = [80.0, 90.0, 100.0] * 7
    cukup = [10.0, 12.0, 15.0] * 7
    buram = [1.2, 1.4, 1.8] * 7
    th, _ = derive_thresholds(bagus, cukup, buram)
    assert th["blur_ratio"] is not None and 1.8 < th["blur_ratio"] < 10.0
    assert th["good_ratio"] is not None and 15.0 < th["good_ratio"] < 80.0


def test_good_ratio_never_derived_from_blur_ratio() -> None:
    bagus = [14.78] * 25
    cukup = [5.0] * 25
    buram = [1.2] * 25
    th, _ = derive_thresholds(bagus, cukup, buram)
    # blur_ratio * 2 tidak boleh dipakai; good_ratio harus dari batas cukup/bagus
    assert th["good_ratio"] is not None
    assert th["good_ratio"] > 5.0
    assert th["good_ratio"] <= 14.78


def test_insufficient_samples_returns_none() -> None:
    th, notes = derive_thresholds([50.0] * 3, [10.0] * 3, [1.0] * 3)
    assert th["blur_ratio"] is None and th["good_ratio"] is None
    assert notes
