"""Background QRunnable workers for non-blocking image scanning and organizing."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import cv2
from PySide6.QtCore import QObject, QRunnable, Signal

from core.analyzer import analyze_single_photo
from core.duplicate_finder import mark_duplicates
from core.file_manager import apply_organization, attach_companion_files, discover_images
from core.models import Category, PhotoItem, ScanConfig


def cleanup_thumbnail_cache(
    cache_dir: Path,
    max_bytes: int = 512 * 1024 * 1024,
    max_files: int = 10000,
) -> None:
    """Evict oldest cached thumbnails if total size or file count exceeds limits."""
    if not cache_dir.exists():
        return
    entries: list[tuple[float, int, Path]] = []
    total_size = 0
    for p in cache_dir.iterdir():
        if p.is_file():
            try:
                st = p.stat()
                entries.append((st.st_mtime, st.st_size, p))
                total_size += st.st_size
            except OSError:
                continue

    if total_size <= max_bytes and len(entries) <= max_files:
        return

    # Oldest first
    entries.sort(key=lambda x: x[0])
    count = len(entries)
    for _, sz, p in entries:
        if total_size <= max_bytes and count <= max_files:
            break
        try:
            p.unlink(missing_ok=True)
            total_size -= sz
            count -= 1
        except OSError:
            continue


def _analyze_task(path: Path, cache_dir: Path, preset) -> PhotoItem:
    cv2.setNumThreads(1)
    return analyze_single_photo(path, cache_dir, preset)


class ScanSignals(QObject):
    progress = Signal(int, int, str, float)  # current, total, filename, eta_seconds
    finished = Signal(list, bool)  # list[PhotoItem], was_cancelled
    error = Signal(str)


class ScanWorker(QRunnable):
    """QRunnable that discovers, analyzes, classifies, and deduplicates photos."""

    def __init__(self, config: ScanConfig, cache_dir: Path) -> None:
        super().__init__()
        self.config = config
        self.cache_dir = cache_dir
        self.signals = ScanSignals()
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            cv2.setNumThreads(1)
            cleanup_thumbnail_cache(self.cache_dir)

            image_paths = discover_images(self.config.source_dir, self.config.output_dir)
            total = len(image_paths)
            if total == 0:
                self.signals.finished.emit([], False)
                return

            results: list[PhotoItem] = []
            last_time = time.monotonic()
            last_count = 0
            ema_rate: float | None = None
            alpha = 0.25
            max_workers = max(2, min(16, (os.cpu_count() or 4) - 1))
            has_large_files = any(
                p.stat().st_size > 20 * 1024 * 1024
                for p in image_paths[:200]
                if p.exists()
            )
            if has_large_files:
                max_workers = min(4, max_workers)

            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_map = {
                    executor.submit(
                        _analyze_task,
                        path,
                        self.cache_dir,
                        self.config.sharpness_preset,
                    ): path
                    for path in image_paths
                }

                done_count = 0
                for future in as_completed(future_map):
                    if self._cancel_event.is_set():
                        executor.shutdown(wait=False, cancel_futures=True)
                        self.signals.finished.emit(results, True)
                        return

                    src_path = future_map[future]
                    try:
                        item = future.result()
                    except Exception as exc:
                        item = PhotoItem(
                            path=src_path,
                            category=Category.TIDAK_TERBACA,
                            reason=f"Gagal menganalisis ({type(exc).__name__}): {str(exc)[:180]}",
                            excluded=True,
                        )
                    results.append(item)
                    done_count += 1

                    now = time.monotonic()
                    dt = now - last_time
                    if dt >= 0.15 or done_count == total:
                        inst_rate = (done_count - last_count) / max(dt, 1e-6)
                        ema_rate = inst_rate if ema_rate is None else (alpha * inst_rate + (1 - alpha) * ema_rate)
                        last_time = now
                        last_count = done_count
                    eta = (total - done_count) / ema_rate if (ema_rate and ema_rate > 0) else 0.0
                    self.signals.progress.emit(done_count, total, src_path.name, eta)

            if self.config.include_raw_sidecars and not self._cancel_event.is_set():
                attach_companion_files(results)

            if Category.DUPLIKAT in self.config.enabled_categories and not self._cancel_event.is_set():
                mark_duplicates(
                    results,
                    hamming_threshold=self.config.duplicate_hamming_threshold,
                    burst_time_window_sec=self.config.burst_time_window_sec,
                    progress_cb=lambda d, t: self.signals.progress.emit(
                        total, total, f"Mencocokkan foto kembar ({d}/{t})...", 0.0
                    ),
                    should_cancel=self._cancel_event.is_set,
                )

            self.signals.finished.emit(results, self._cancel_event.is_set())
        except Exception as exc:
            self.signals.error.emit(str(exc))


class OrganizeSignals(QObject):
    progress = Signal(int, int, str)  # done, total, filename
    finished = Signal(
        int, int, str, bool, int, object
    )  # success, errors, log_path, cancelled, remaining, status
    error = Signal(str)


class OrganizeWorker(QRunnable):
    """QRunnable that moves or copies non-excluded photos in the background."""

    def __init__(self, items: list[PhotoItem], config: ScanConfig) -> None:
        super().__init__()
        self.items = items
        self.config = config
        self.signals = OrganizeSignals()
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            def _cb(done: int, total: int, name: str) -> None:
                self.signals.progress.emit(done, total, name)

            status: dict[str, object] = {}
            success, errors, log_path = apply_organization(
                items=self.items,
                output_dir=self.config.output_dir,
                mode=self.config.action_mode,
                enabled_categories=self.config.enabled_categories,
                progress_cb=_cb,
                should_cancel=self._cancel_event.is_set,
                status_out=status,
                include_raw_sidecars=self.config.include_raw_sidecars,
                group_by_date=self.config.group_by_date,
            )
            self.signals.finished.emit(
                success,
                errors,
                str(log_path),
                bool(status.get("cancelled", False)),
                int(status.get("remaining", 0)),
                status,
            )
        except Exception as exc:
            self.signals.error.emit(str(exc))
