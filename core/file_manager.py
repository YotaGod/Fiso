"""Safe file operations, RAW+XMP companion pairing, folder scanning, and append-only undo journal."""

from __future__ import annotations

import json
import os
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from core.models import (
    Category,
    FileActionMode,
    PhotoItem,
    RAW_AND_SIDECAR_EXTENSIONS,
    RAW_EXTENSIONS,
    SUPPORTED_EXTENSIONS,
)


CATEGORY_FOLDER_NAMES: dict[Category, str] = {
    Category.BAGUS: "Bagus",
    Category.CUKUP: "Cukup",
    Category.BURAM: "Buram",
    Category.SANGAT_BURAM: "Sangat Buram",
    Category.DUPLIKAT: "Duplikat",
    Category.SCREENSHOT: "Screenshot",
    Category.TIDAK_TERBACA: "Tidak Terbaca",
}

# Nama folder dari versi sebelumnya / nilai enum lama, tetap dilewati saat scan
# supaya hasil scan lama tidak terbaca ulang sebagai foto baru.
LEGACY_CATEGORY_FOLDER_NAMES: frozenset[str] = frozenset({
    "Duplikat & Screenshot",
    "Buram (Blur)",
})

UNDO_JOURNAL_FILENAME = "undo_journal.jsonl"
LEGACY_UNDO_LOG_FILENAME = "undo_log.json"


def discover_images(
    source_dir: Path,
    output_dir: Optional[Path] = None,
) -> list[Path]:
    """Recursively find supported image files, skipping output subfolders safely."""
    if not source_dir.exists() or not source_dir.is_dir():
        return []

    resolved_source = source_dir.resolve()
    resolved_output: Optional[Path] = None
    skip_top_category_folders = True

    if output_dir is not None:
        cand = output_dir.resolve()
        if cand == resolved_source:
            skip_top_category_folders = True
        elif cand.is_relative_to(resolved_source):
            resolved_output = cand
            skip_top_category_folders = False
        else:
            # Output berada di luar source_dir: subfolder pengguna bernama "Bagus" dsb.
            # di dalam source_dir adalah album asli pengguna dan tetap harus dipindai.
            skip_top_category_folders = False

    skip_names = set(CATEGORY_FOLDER_NAMES.values()) | set(LEGACY_CATEGORY_FOLDER_NAMES)
    images: list[Path] = []
    seen_resolved: set[Path] = set()

    for path in source_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue

        try:
            resolved_path = path.resolve()
        except OSError:
            continue

        if resolved_path in seen_resolved:
            continue

        if resolved_output is not None and resolved_path.is_relative_to(resolved_output):
            continue

        if skip_top_category_folders:
            try:
                rel_parts = resolved_path.relative_to(resolved_source).parts
                if rel_parts and rel_parts[0] in skip_names:
                    continue
            except ValueError:
                pass

        seen_resolved.add(resolved_path)
        images.append(path)

    return sorted(images)


def count_raw_only_files(source_dir: Path, output_dir: Optional[Path] = None) -> int:
    """Count camera RAW files in source_dir (useful when 0 raster photos are found)."""
    if not source_dir.exists() or not source_dir.is_dir():
        return 0
    resolved_source = source_dir.resolve()
    resolved_output: Optional[Path] = None
    if output_dir is not None:
        cand = output_dir.resolve()
        if cand != resolved_source and cand.is_relative_to(resolved_source):
            resolved_output = cand

    count = 0
    for path in source_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in RAW_EXTENSIONS:
            continue
        try:
            rp = path.resolve()
            if resolved_output is not None and rp.is_relative_to(resolved_output):
                continue
        except OSError:
            continue
        count += 1
    return count


def _base_stem_for_companion(file_path: Path) -> Optional[str]:
    """Return lowercase base stem if file_path is a RAW or XMP sidecar, else None.

    Supports both `DSC0001.ARW` / `DSC0001.xmp` (stem = `dsc0001`) and chained
    sidecars like `DSC0001.JPG.xmp` / `DSC0001.ARW.xmp` (base stem = `dsc0001`).
    """
    suffix_low = file_path.suffix.lower()
    if suffix_low not in RAW_AND_SIDECAR_EXTENSIONS:
        return None
    stem = file_path.stem
    inner_ext = Path(stem).suffix.lower()
    if suffix_low == ".xmp" and (inner_ext in SUPPORTED_EXTENSIONS or inner_ext in RAW_EXTENSIONS):
        return Path(stem).stem.lower()
    return stem.lower()


def attach_companion_files(items: list[PhotoItem]) -> None:
    """Pair each PhotoItem with same-folder RAW & XMP sidecars in O(N) directory scans."""
    by_parent: dict[Path, list[PhotoItem]] = defaultdict(list)
    for it in items:
        it.companion_files.clear()
        by_parent[it.path.parent].append(it)

    claimed_companions: set[Path] = set()
    for parent_dir, dir_items in by_parent.items():
        if not parent_dir.exists() or not parent_dir.is_dir():
            continue

        companions_by_stem: dict[str, list[Path]] = defaultdict(list)
        try:
            for entry in sorted(parent_dir.iterdir()):
                if not entry.is_file():
                    continue
                base_stem = _base_stem_for_companion(entry)
                if base_stem is not None:
                    companions_by_stem[base_stem].append(entry)
        except OSError:
            continue

        if not companions_by_stem:
            continue

        for it in dir_items:
            stem_key = it.path.stem.lower()
            for comp in companions_by_stem.get(stem_key, ()):
                if comp not in claimed_companions and comp != it.path:
                    it.companion_files.append(comp)
                    claimed_companions.add(comp)


def _companion_destination(primary_dest: Path, primary_src: Path, comp_src: Path) -> Path:
    """Compute destination filename for a companion file preserving primary_dest's stem."""
    # Example 1: DSC0001.JPG -> DSC0001_1.JPG, comp DSC0001.ARW -> DSC0001_1.ARW
    # Example 2: DSC0001.JPG -> DSC0001_1.JPG, comp DSC0001.ARW.xmp -> DSC0001_1.ARW.xmp
    comp_name = comp_src.name
    src_stem = primary_src.stem
    if comp_name.lower().startswith(src_stem.lower() + "."):
        tail_suffixes = comp_name[len(src_stem):]  # preserves e.g. ".ARW" or ".ARW.xmp"
    else:
        tail_suffixes = comp_src.suffix
    return _unique_destination(primary_dest.parent / f"{primary_dest.stem}{tail_suffixes}")


def _new_session_journal_path(output_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    cand = output_dir / f"undo_journal.{stamp}.jsonl"
    counter = 1
    while cand.exists():
        cand = output_dir / f"undo_journal.{stamp}_{counter}.jsonl"
        counter += 1
    return cand


def _unique_destination(dest_path: Path) -> Path:
    if not dest_path.exists():
        return dest_path
    stem = dest_path.stem
    suffix = dest_path.suffix
    parent = dest_path.parent
    counter = 1
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def _date_subfolder_for_item(item: PhotoItem) -> str:
    """Return YYYY-MM-DD from EXIF timestamp, falling back to file mtime."""
    ts = item.metrics.exif_timestamp
    if ts is None:
        try:
            ts = item.path.stat().st_mtime
        except OSError:
            return "Tanpa-Tanggal"
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except (ValueError, OSError, OverflowError):
        return "Tanpa-Tanggal"


def apply_organization(
    items: list[PhotoItem],
    output_dir: Path,
    mode: FileActionMode,
    enabled_categories: set[Category],
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    status_out: Optional[dict[str, object]] = None,
    include_raw_sidecars: bool = False,
    group_by_date: bool = False,
) -> tuple[int, int, Path]:
    """Move or copy non-excluded items into category subfolders with append-only journaling.

    Optional `status_out` dict is populated with:
      {"cancelled": bool, "total": int, "remaining": int, "failed": list[tuple[str, str]],
       "companions": int, "companion_errors": int, "companion_failed": list[tuple[str, str]],
       "companion_left_in_source": list[str], "missing_count": int, "missing_files": list[str]}
    while keeping the 3-tuple return signature backward-compatible.
    """
    candidates = [
        it for it in items
        if not it.excluded and it.category in enabled_categories
    ]
    targets: list[PhotoItem] = []
    missing_items: list[PhotoItem] = []
    for it in candidates:
        if it.path.exists():
            targets.append(it)
        else:
            missing_items.append(it)

    total = len(targets)
    failed_list: list[tuple[str, str]] = []
    companion_failed: list[tuple[str, str]] = []
    companion_left_in_source: list[str] = []
    missing_files: list[str] = []
    companion_count = 0
    companion_errors = 0
    missing_count = 0

    for it in missing_items:
        missing_count += 1
        missing_files.append(it.path.name)
        failed_list.append((it.path.name, "file tidak ditemukan saat pemrosesan"))

    if total == 0:
        if status_out is not None:
            status_out["cancelled"] = False
            status_out["total"] = 0
            status_out["remaining"] = 0
            status_out["failed"] = failed_list
            status_out["companions"] = 0
            status_out["companion_errors"] = 0
            status_out["companion_failed"] = companion_failed
            status_out["companion_left_in_source"] = companion_left_in_source
            status_out["missing_count"] = missing_count
            status_out["missing_files"] = missing_files
        return 0, 0, output_dir / UNDO_JOURNAL_FILENAME

    output_dir.mkdir(parents=True, exist_ok=True)
    journal_path = _new_session_journal_path(output_dir)
    success_count = 0
    error_count = 0
    cancelled = False
    wrote_journal_entry = False

    with journal_path.open("a", encoding="utf-8") as jf:
        for idx, item in enumerate(targets, start=1):
            if should_cancel and should_cancel():
                cancelled = True
                break

            if progress_cb:
                progress_cb(idx, total, item.path.name)

            if not item.path.exists():
                missing_count += 1
                missing_files.append(item.path.name)
                failed_list.append((item.path.name, "file tidak ditemukan saat pemrosesan"))
                continue

            folder_name = CATEGORY_FOLDER_NAMES[item.category]
            dest_dir = output_dir / folder_name
            if group_by_date:
                dest_dir = dest_dir / _date_subfolder_for_item(item)
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_path = _unique_destination(dest_dir / item.path.name)
                src_size = item.path.stat().st_size
            except Exception as exc:
                error_count += 1
                failed_list.append((item.path.name, str(exc)))
                continue

            entry = {
                "action": mode.value,
                "source": str(item.path),
                "destination": str(dest_path),
                "category": item.category.value,
                "size": src_size,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
            }
            jf.write(json.dumps(entry, ensure_ascii=False) + "\n")
            wrote_journal_entry = True
            jf.flush()
            os.fsync(jf.fileno())

            try:
                if mode == FileActionMode.MOVE:
                    shutil.move(str(item.path), str(dest_path))
                else:
                    shutil.copy2(str(item.path), str(dest_path))
                success_count += 1
            except Exception as exc:
                error_count += 1
                failed_list.append((item.path.name, str(exc)))
                continue

            if include_raw_sidecars and item.companion_files:
                for comp_src in item.companion_files:
                    if not comp_src.exists():
                        companion_errors += 1
                        msg = "file pendamping tidak ditemukan saat pemrosesan"
                        failed_list.append((comp_src.name, msg))
                        companion_failed.append((comp_src.name, msg))
                        continue
                    try:
                        comp_dst = _companion_destination(dest_path, item.path, comp_src)
                        comp_size = comp_src.stat().st_size
                    except Exception as exc:
                        companion_errors += 1
                        msg = str(exc)
                        failed_list.append((comp_src.name, msg))
                        companion_failed.append((comp_src.name, msg))
                        if mode == FileActionMode.MOVE and comp_src.exists():
                            companion_left_in_source.append(comp_src.name)
                        continue

                    comp_entry = {
                        "action": mode.value,
                        "source": str(comp_src),
                        "destination": str(comp_dst),
                        "category": item.category.value,
                        "size": comp_size,
                        "companion": True,
                        "timestamp": datetime.now().isoformat(timespec="seconds"),
                    }
                    jf.write(json.dumps(comp_entry, ensure_ascii=False) + "\n")
                    wrote_journal_entry = True
                    jf.flush()
                    os.fsync(jf.fileno())

                    try:
                        if mode == FileActionMode.MOVE:
                            shutil.move(str(comp_src), str(comp_dst))
                        else:
                            shutil.copy2(str(comp_src), str(comp_dst))
                        companion_count += 1
                    except Exception as exc:
                        companion_errors += 1
                        msg = str(exc)
                        failed_list.append((comp_src.name, msg))
                        companion_failed.append((comp_src.name, msg))
                        if mode == FileActionMode.MOVE and comp_src.exists():
                            companion_left_in_source.append(comp_src.name)

    if not wrote_journal_entry:
        journal_path.unlink(missing_ok=True)

    if status_out is not None:
        status_out["cancelled"] = cancelled
        status_out["total"] = total
        status_out["remaining"] = max(0, total - (success_count + error_count + missing_count))
        status_out["failed"] = failed_list
        status_out["companions"] = companion_count
        status_out["companion_errors"] = companion_errors
        status_out["companion_failed"] = companion_failed
        status_out["companion_left_in_source"] = companion_left_in_source
        status_out["missing_count"] = missing_count
        status_out["missing_files"] = missing_files

    return success_count, error_count, journal_path


def _load_operations(output_dir: Path) -> tuple[Optional[Path], list[dict[str, object]], bool]:
    """Load operations from the latest session journal, legacy undo_journal.jsonl, or undo_log.json."""
    if output_dir.exists():
        session_journals = sorted(
            p
            for p in output_dir.glob("undo_journal.*.jsonl")
            if not p.name.endswith(".undone.jsonl")
        )
        if session_journals:
            latest = session_journals[-1]
            ops: list[dict[str, object]] = []
            for line in latest.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                ops.append(json.loads(line))
            return latest, ops, False

    journal_path = output_dir / UNDO_JOURNAL_FILENAME
    if journal_path.exists():
        ops = []
        for line in journal_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            ops.append(json.loads(line))
        return journal_path, ops, False

    legacy_path = output_dir / LEGACY_UNDO_LOG_FILENAME
    if legacy_path.exists():
        data = json.loads(legacy_path.read_text(encoding="utf-8"))
        return legacy_path, data.get("operations", []), True

    return None, [], False


def undo_last_operation(output_dir: Path) -> tuple[bool, str]:
    """Revert operations transactionally while protecting user-modified files."""
    log_path, operations, is_legacy = _load_operations(output_dir)
    if log_path is None:
        return False, "File journal undo tidak ditemukan di folder tujuan."

    if not operations:
        return False, "Tidak ada operasi untuk dibatalkan."

    reverted = 0
    failed_files: list[str] = []

    for op in reversed(operations):
        action = op.get("action")
        src = Path(str(op["source"]))
        dst = Path(str(op["destination"]))

        if not dst.exists():
            continue

        expected_size = op.get("size")
        if expected_size is not None:
            try:
                current_size = dst.stat().st_size
                if current_size != int(expected_size):  # type: ignore[arg-type]
                    failed_files.append(
                        f"{dst.name} (file telah berubah sejak dirapikan)"
                    )
                    continue
            except OSError as exc:
                failed_files.append(f"{dst.name} ({exc})")
                continue

        try:
            if action == FileActionMode.MOVE.value:
                src.parent.mkdir(parents=True, exist_ok=True)
                target_src = _unique_destination(src)
                shutil.move(str(dst), str(target_src))
                reverted += 1
            elif action == FileActionMode.COPY.value:
                dst.unlink()
                reverted += 1
        except Exception as exc:
            failed_files.append(f"{dst.name} ({exc})")

    # Remove empty date subfolders and category folders
    for folder_name in set(CATEGORY_FOLDER_NAMES.values()) | set(LEGACY_CATEGORY_FOLDER_NAMES):
        folder = output_dir / folder_name
        if folder.exists() and folder.is_dir():
            for sub in list(folder.iterdir()):
                if sub.is_dir():
                    try:
                        sub.rmdir()
                    except OSError:
                        pass
            try:
                folder.rmdir()
            except OSError:
                pass

    if failed_files:
        preview = ", ".join(failed_files[:5])
        suffix = f" (+{len(failed_files) - 5} lainnya)" if len(failed_files) > 5 else ""
        return (
            False,
            f"Undo selesai sebagian: {reverted} berhasil, {len(failed_files)} dilewati/gagal ({preview}{suffix}). "
            "File yang sudah berubah tidak disentuh dan journal dipertahankan.",
        )

    if is_legacy:
        log_path.unlink(missing_ok=True)
    else:
        undone_path = log_path.with_name(f"{log_path.stem}.undone.jsonl")
        counter = 1
        while undone_path.exists():
            undone_path = log_path.with_name(f"{log_path.stem}_{counter}.undone.jsonl")
            counter += 1
        log_path.rename(undone_path)

    return True, f"Berhasil membatalkan {reverted} operasi file."
