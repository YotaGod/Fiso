"""Screen 3: Virtualized Safe Preview with Lightbox zoom, sorting, disk-space check, and CSV/Lightroom export."""

from __future__ import annotations

import csv
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QRect,
    QSize,
    QSortFilterProxyModel,
    QThreadPool,
    QUrl,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QImageReader,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPixmapCache,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListView,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from core.models import Category, FileActionMode, PhotoItem, ScanConfig
from ui.workers import OrganizeWorker

CARD_W = 212
CARD_H = 248
THUMB_W = 196
THUMB_H = 140


def _format_bytes(num_bytes: int) -> str:
    if num_bytes >= 1024 ** 3:
        return f"{num_bytes / (1024 ** 3):.2f} GB"
    if num_bytes >= 1024 ** 2:
        return f"{num_bytes / (1024 ** 2):.1f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


def estimate_payload_bytes(
    items: list[PhotoItem],
    enabled_categories: set[Category],
    include_raw_sidecars: bool = False,
) -> int:
    """Hitung total ukuran byte semua file aktif yang akan diproses."""
    total_bytes = 0
    for it in items:
        if it.excluded or it.category not in enabled_categories:
            continue
        try:
            if it.path.exists():
                total_bytes += it.path.stat().st_size
        except OSError:
            continue
        if include_raw_sidecars and it.companion_files:
            for comp in it.companion_files:
                try:
                    if comp.exists():
                        total_bytes += comp.stat().st_size
                except OSError:
                    continue
    return total_bytes


def space_warning_message(
    needed_bytes: int,
    free_bytes: int,
    output_dir: Path,
) -> str | None:
    """Kembalikan pesan peringatan jika ruang kosong disk tidak cukup, atau None jika aman."""
    if needed_bytes <= free_bytes:
        return None
    return (
        f"Ruang penyimpanan di folder tujuan tidak cukup.\n\n"
        f"Tujuan: {output_dir}\n"
        f"Dibutuhkan: {_format_bytes(needed_bytes)}\n"
        f"Tersedia: {_format_bytes(free_bytes)}\n\n"
        "Kosongkan ruang disk atau pilih drive lain sebelum melanjutkan."
    )


def build_confirm_message(items: list[PhotoItem], config: ScanConfig) -> str:
    """Susun isi dialog konfirmasi: rincian kategori + peringatan keselamatan.

    Dipisah dari widget supaya bisa diuji tanpa QApplication. Yang dihitung hanya
    foto yang tidak dikecualikan dan kategorinya diaktifkan, sama dengan
    `apply_organization`.
    """
    aktif = [
        it
        for it in items
        if not it.excluded and it.category in config.enabled_categories
    ]
    counts: dict[Category, int] = {cat: 0 for cat in Category}
    for it in aktif:
        counts[it.category] += 1

    unreadable_total = sum(1 for it in items if it.category is Category.TIDAK_TERBACA)
    companion_total = (
        sum(len(it.companion_files) for it in aktif)
        if config.include_raw_sidecars
        else 0
    )

    lines = [
        f"Akan {config.action_mode.value.lower()} {len(aktif):,} foto ke:",
        str(config.output_dir),
        "",
        f"Total: {len(aktif):,} foto",
    ]
    for cat in Category:
        if cat not in config.enabled_categories:
            continue
        lines.append(f"  {cat.value}: {counts[cat]:,}")

    if companion_total > 0:
        lines.append(f"  File RAW/XMP pendamping: +{companion_total:,} file")

    inactive_counts: dict[Category, int] = {}
    for it in items:
        if (
            not it.excluded
            and it.category not in config.enabled_categories
            and it.category is not Category.TIDAK_TERBACA
        ):
            inactive_counts[it.category] = inactive_counts.get(it.category, 0) + 1
    if inactive_counts:
        inactive_total = sum(inactive_counts.values())
        breakdown = ", ".join(
            f"{cat.value}: {inactive_counts[cat]:,}"
            for cat in Category
            if cat in inactive_counts
        )
        lines.append(
            f"  Tidak akan diproses karena kategorinya tidak dicentang: "
            f"{inactive_total:,} foto ({breakdown})"
        )

    if config.group_by_date:
        lines.append("  Subfolder tanggal: aktif (Kategori/YYYY-MM-DD/)")

    if config.action_mode is FileActionMode.COPY:
        lines += ["", "Mode Salin: file asli tetap di tempatnya."]
    else:
        lines += [
            "",
            "Mode Pindahkan: file asli dipindahkan dari folder sumber.",
            'Jika ada kekeliruan, gunakan "Batalkan Perubahan Terakhir (Undo)" di Pengaturan Lanjutan.',
        ]

    buram = counts[Category.BURAM]
    if buram:
        lines += [
            "",
            f"Perhatian: {buram:,} foto di kategori Buram (Blur) berbatasan dengan Cukup. "
            "Periksa thumbnail sebelum menghapus folder hasil.",
        ]

    if unreadable_total > 0:
        lines += [
            "",
            f"Catatan: {unreadable_total:,} file tidak terbaca dilewati dan tidak diproses.",
        ]

    lines += ["", "Lanjutkan?"]
    return "\n".join(lines)


class PhotoDetailDialog(QDialog):
    """Lightbox dialog with Next/Prev navigation and keyboard shortcuts (1/2/3/4/X)."""

    QUICK_CATEGORIES: tuple[tuple[int, Category, str], ...] = (
        (Qt.Key.Key_1, Category.BAGUS, "1: Bagus"),
        (Qt.Key.Key_2, Category.CUKUP, "2: Cukup"),
        (Qt.Key.Key_3, Category.BURAM, "3: Buram"),
        (Qt.Key.Key_4, Category.SANGAT_BURAM, "4: Sangat Buram"),
    )

    def __init__(
        self,
        model: PhotoListModel,
        source_rows: list[int],
        current_pos: int,
        exclude_label: str,
        on_item_changed,
        parent: QWidget | None = None,
        enabled_categories: set[Category] | None = None,
        on_inactive_category: Callable[[Category], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._source_rows = source_rows
        self._pos = max(0, min(current_pos, len(source_rows) - 1))
        self._exclude_label = exclude_label
        self._on_item_changed = on_item_changed
        self._enabled_categories = enabled_categories
        self._on_inactive_category = on_inactive_category
        self._cat_buttons: dict[Category, QPushButton] = {}
        self.resize(940, 720)
        self._build_ui()
        self._render_current()

    @property
    def item(self) -> PhotoItem:
        row = self._source_rows[self._pos]
        return self._model._items[row]

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.img_label = QLabel()
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label.setStyleSheet("background-color: #0E1013; border-radius: 8px;")
        self.img_label.setMinimumSize(640, 420)
        layout.addWidget(self.img_label, 1)

        self.info_lbl = QLabel()
        self.info_lbl.setWordWrap(True)
        self.info_lbl.setStyleSheet("color: #D0D6E0; font-size: 12px;")
        layout.addWidget(self.info_lbl)

        self.inactive_warning_lbl = QLabel()
        self.inactive_warning_lbl.setWordWrap(True)
        self.inactive_warning_lbl.setStyleSheet(
            "background-color: #451A03; color: #FCD34D; "
            "border: 1px solid #F59E0B; border-radius: 6px; padding: 6px 10px; font-weight: 600;"
        )
        self.inactive_warning_lbl.hide()
        layout.addWidget(self.inactive_warning_lbl)

        # Quick category reassignment bar
        cat_row = QHBoxLayout()
        cat_row.addWidget(QLabel("Pindah Kategori:"))
        for _key, cat, label in self.QUICK_CATEGORIES:
            btn = QPushButton(label)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _checked=False, c=cat: self._assign_category(c))
            self._cat_buttons[cat] = btn
            cat_row.addWidget(btn)
        cat_row.addStretch(1)
        hint = QLabel("Pintasan: ←/→ Geser | 1-4 Pindah | X/Spasi Kecualikan | Esc Tutup")
        hint.setStyleSheet("color: #8A94A6; font-size: 11px;")
        cat_row.addWidget(hint)
        layout.addLayout(cat_row)

        btn_row = QHBoxLayout()
        self.prev_btn = QPushButton("← Sebelumnya")
        self.prev_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.prev_btn.clicked.connect(lambda: self._step(-1))
        self.next_btn = QPushButton("Berikutnya →")
        self.next_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.next_btn.clicked.connect(lambda: self._step(1))
        btn_row.addWidget(self.prev_btn)
        btn_row.addWidget(self.next_btn)

        self.excl_cb = QCheckBox(self._exclude_label)
        self.excl_cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.excl_cb.toggled.connect(self._handle_toggle)
        btn_row.addWidget(self.excl_cb)
        btn_row.addStretch(1)

        open_btn = QPushButton("Buka di Aplikasi Foto")
        open_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        open_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.item.path)))
        )
        close_btn = QPushButton("Tutup")
        close_btn.setObjectName("primaryButton")
        close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(open_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _render_current(self) -> None:
        item = self.item
        self.setWindowTitle(
            f"Pratinjau Foto ({self._pos + 1}/{len(self._source_rows)}) — {item.path.name}"
        )
        pix = self._load_large_pixmap(item.path, max_side=1200)
        if pix is None and item.thumbnail_path and item.thumbnail_path.exists():
            pix = QPixmap(str(item.thumbnail_path))
        if pix is not None and not pix.isNull():
            self.img_label.setPixmap(
                pix.scaled(
                    880,
                    470,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            self.img_label.setPixmap(QPixmap())
            self.img_label.setText("Pratinjau gambar tidak dapat dimuat.")

        m = item.metrics
        mp = (m.width * m.height) / 1_000_000.0 if (m.width and m.height) else 0.0
        comp_names = ", ".join(c.name for c in item.companion_files) if item.companion_files else "Tidak ada"
        info_lines = [
            f"<b>File:</b> {item.path.name} &nbsp;|&nbsp; <b>Kategori:</b> {item.category.value}",
            f"<b>Resolusi:</b> {m.width}×{m.height} ({mp:.1f} MP) &nbsp;|&nbsp; "
            f"<b>Skor Ketajaman:</b> {m.sharpness_ratio:.2f} &nbsp;|&nbsp; "
            f"<b>Pencahayaan:</b> {m.brightness_mean:.0f}/255 &nbsp;|&nbsp; "
            f"<b>Kontras:</b> {m.contrast_std:.0f}",
            f"<b>Alasan:</b> {item.reason}",
            f"<b>Pendamping RAW/XMP:</b> {comp_names}",
        ]
        self.info_lbl.setText("<br>".join(info_lines))

        if (
            self._enabled_categories is not None
            and item.category not in self._enabled_categories
            and item.category is not Category.TIDAK_TERBACA
        ):
            self.inactive_warning_lbl.setText(
                "Kategori ini tidak dicentang di Pengaturan → foto ini tidak akan disalin/dipindah."
            )
            self.inactive_warning_lbl.show()
        else:
            self.inactive_warning_lbl.hide()

        self.excl_cb.blockSignals(True)
        self.excl_cb.setChecked(item.excluded)
        self.excl_cb.blockSignals(False)

        self.prev_btn.setEnabled(self._pos > 0)
        self.next_btn.setEnabled(self._pos < len(self._source_rows) - 1)

        for cat, btn in self._cat_buttons.items():
            if cat is item.category:
                btn.setStyleSheet("background-color: #2563EB; color: #FFFFFF; font-weight: 700;")
            else:
                btn.setStyleSheet("")

    def _step(self, delta: int) -> None:
        nxt = self._pos + delta
        if 0 <= nxt < len(self._source_rows):
            self._pos = nxt
            self._render_current()

    def _assign_category(self, cat: Category) -> None:
        row = self._source_rows[self._pos]
        if self._model.set_category(row, cat):
            if (
                self._enabled_categories is not None
                and cat not in self._enabled_categories
                and self._on_inactive_category is not None
            ):
                self._on_inactive_category(cat)
            self._on_item_changed()
            self._render_current()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Left:
            self._step(-1)
            return
        if key == Qt.Key.Key_Right:
            self._step(1)
            return
        if key in (Qt.Key.Key_X, Qt.Key.Key_Space):
            self.excl_cb.toggle()
            return
        for sc_key, cat, _ in self.QUICK_CATEGORIES:
            if key == sc_key:
                self._assign_category(cat)
                return
        super().keyPressEvent(event)

    @staticmethod
    def _load_large_pixmap(path: Path, max_side: int = 1200) -> QPixmap | None:
        if not path.exists():
            return None
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        sz = reader.size()
        if sz.isValid() and max(sz.width(), sz.height()) > max_side:
            scale = max_side / float(max(sz.width(), sz.height()))
            reader.setScaledSize(
                QSize(max(1, int(sz.width() * scale)), max(1, int(sz.height() * scale)))
            )
        img = reader.read()
        if img.isNull():
            return None
        return QPixmap.fromImage(img)

    def _handle_toggle(self, checked: bool) -> None:
        if self.item.excluded != checked:
            row = self._source_rows[self._pos]
            self._model.toggle_excluded(row)
            self._on_item_changed()


class DuplicateCompareDialog(QDialog):
    """Side-by-side comparison between Primary (kept) and Duplicate photo with swap action."""

    def __init__(
        self,
        model: PhotoListModel,
        dup_row: int,
        exclude_label: str,
        on_item_changed,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._dup_row = dup_row
        self._exclude_label = exclude_label
        self._on_item_changed = on_item_changed
        self.setWindowTitle("Bandingkan Foto Utama vs Duplikat")
        self.resize(1040, 660)
        self._build_ui()
        self._render()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        cols = QHBoxLayout()
        cols.setSpacing(14)

        self.pri_title, self.pri_img, self.pri_info = self._make_side_panel(cols, "#10B981")
        self.dup_title, self.dup_img, self.dup_info = self._make_side_panel(cols, "#F59E0B")
        root.addLayout(cols, 1)

        btn_row = QHBoxLayout()
        self.excl_cb = QCheckBox(self._exclude_label)
        self.excl_cb.toggled.connect(self._on_exclude_toggled)
        btn_row.addWidget(self.excl_cb)
        btn_row.addStretch(1)

        self.swap_btn = QPushButton("Jadikan Foto Kanan sebagai Utama (Tukar)")
        self.swap_btn.setObjectName("primaryButton")
        self.swap_btn.clicked.connect(self._on_swap)
        close_btn = QPushButton("Tutup")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.swap_btn)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

    @staticmethod
    def _make_side_panel(parent_layout: QHBoxLayout, accent: str) -> tuple[QLabel, QLabel, QLabel]:
        col = QVBoxLayout()
        title = QLabel()
        title.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {accent};")
        img = QLabel()
        img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img.setMinimumSize(460, 380)
        img.setStyleSheet("background-color: #0E1013; border-radius: 8px;")
        info = QLabel()
        info.setWordWrap(True)
        info.setStyleSheet("color: #D0D6E0; font-size: 12px;")
        col.addWidget(title)
        col.addWidget(img, 1)
        col.addWidget(info)
        parent_layout.addLayout(col, 1)
        return title, img, info

    @staticmethod
    def _set_side_content(title_lbl: QLabel, img_lbl: QLabel, info_lbl: QLabel, heading: str, item: PhotoItem) -> None:
        title_lbl.setText(heading)
        pix = PhotoDetailDialog._load_large_pixmap(item.path, max_side=900)
        if pix is None and item.thumbnail_path and item.thumbnail_path.exists():
            pix = QPixmap(str(item.thumbnail_path))
        if pix is not None and not pix.isNull():
            img_lbl.setPixmap(
                pix.scaled(470, 390, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        else:
            img_lbl.setPixmap(QPixmap())
            img_lbl.setText("Pratinjau tidak tersedia")

        m = item.metrics
        mp = (m.width * m.height) / 1_000_000.0 if (m.width and m.height) else 0.0
        info_lbl.setText(
            f"<b>{item.path.name}</b><br>"
            f"Kategori: {item.category.value} | Resolusi: {m.width}×{m.height} ({mp:.1f} MP)<br>"
            f"Skor Ketajaman: {m.sharpness_ratio:.2f} | {item.reason}"
        )

    def _render(self) -> None:
        dup_item = self._model._items[self._dup_row]
        pri_row = self._model.find_row_by_path(dup_item.duplicate_of)
        if pri_row is None:
            self.swap_btn.setEnabled(False)
            return
        pri_item = self._model._items[pri_row]
        self._set_side_content(
            self.pri_title, self.pri_img, self.pri_info, "FOTO UTAMA (Dipertahankan)", pri_item
        )
        self._set_side_content(
            self.dup_title, self.dup_img, self.dup_info, "FOTO DUPLIKAT (Kandidat)", dup_item
        )
        self.excl_cb.blockSignals(True)
        self.excl_cb.setChecked(dup_item.excluded)
        self.excl_cb.blockSignals(False)

    def _on_exclude_toggled(self, checked: bool) -> None:
        dup_item = self._model._items[self._dup_row]
        if dup_item.excluded != checked:
            self._model.toggle_excluded(self._dup_row)
            self._on_item_changed()

    def _on_swap(self) -> None:
        old_pri_row = self._model.find_row_by_path(self._model._items[self._dup_row].duplicate_of)
        if self._model.swap_duplicate_primary(self._dup_row) and old_pri_row is not None:
            # Sekarang posisi dup/pri bertukar peran: perbarui pointer ke duplikat baru (old_pri_row)
            self._dup_row = old_pri_row
            self._on_item_changed()
            self._render()


class PhotoListModel(QAbstractListModel):
    """Lightweight model for thousands of PhotoItems with lazy QPixmapCache loading."""

    ITEM_ROLE = Qt.ItemDataRole.UserRole + 1

    def __init__(self, items: list[PhotoItem] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[PhotoItem] = items or []
        self._enabled_categories: set[Category] | None = None

    def set_enabled_categories(self, enabled: set[Category] | None) -> None:
        self._enabled_categories = enabled
        if self._items:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._items) - 1, 0),
                [Qt.ItemDataRole.ToolTipRole, self.ITEM_ROLE],
            )

    def set_items(self, items: list[PhotoItem]) -> None:
        self.beginResetModel()
        self._items = items
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | None = None) -> int:
        if parent is not None and parent.isValid():
            return 0
        return len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]

        if role == self.ITEM_ROLE:
            return item
        if role == Qt.ItemDataRole.DisplayRole:
            return item.path.name
        if role == Qt.ItemDataRole.ToolTipRole:
            comp_note = (
                f"\nPendamping: {', '.join(c.name for c in item.companion_files)}"
                if item.companion_files
                else ""
            )
            inactive_note = (
                "\nPERHATIAN: Kategori ini tidak dicentang di Pengaturan → foto ini tidak akan disalin/dipindah."
                if (
                    self._enabled_categories is not None
                    and not item.excluded
                    and item.category not in self._enabled_categories
                    and item.category is not Category.TIDAK_TERBACA
                )
                else ""
            )
            return (
                f"{item.path}\n{item.reason}{comp_note}{inactive_note}"
                "\n(Klik ganda untuk memperbesar)"
            )
        if role == Qt.ItemDataRole.DecorationRole:
            if item.thumbnail_path and item.thumbnail_path.exists():
                key = str(item.thumbnail_path)
                pix = QPixmapCache.find(key)
                if pix is None:
                    raw = QPixmap(key)
                    if not raw.isNull():
                        pix = raw.scaled(
                            THUMB_W,
                            THUMB_H,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                        QPixmapCache.insert(key, pix)
                return pix
            return None
        return None

    def toggle_excluded(self, row: int) -> None:
        if 0 <= row < len(self._items):
            self._items[row].excluded = not self._items[row].excluded
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [self.ITEM_ROLE])

    def set_category(self, row: int, category: Category) -> bool:
        """Pindahkan item pada `row` ke kategori baru secara manual."""
        if not (0 <= row < len(self._items)):
            return False
        item = self._items[row]
        if item.category is category:
            return False
        prev_label = item.category.value
        item.category = category
        item.reason = f"Dipilih manual ke {category.value} (sebelumnya: {prev_label})"
        if category is not Category.TIDAK_TERBACA:
            item.excluded = False
        idx = self.index(row, 0)
        self.dataChanged.emit(idx, idx, [self.ITEM_ROLE])
        return True

    def find_row_by_path(self, target_path: Path | None) -> int | None:
        if target_path is None:
            return None
        for idx, it in enumerate(self._items):
            if it.path == target_path:
                return idx
        return None

    def swap_duplicate_primary(self, dup_row: int) -> bool:
        """Tukar peran: jadikan foto duplikat sebagai Primary dan pindahkan Primary lama ke Duplikat."""
        if not (0 <= dup_row < len(self._items)):
            return False
        dup_item = self._items[dup_row]
        pri_row = self.find_row_by_path(dup_item.duplicate_of)
        if pri_row is None or pri_row == dup_row:
            return False

        pri_item = self._items[pri_row]
        old_pri_path = pri_item.path
        target_cat = (
            pri_item.category
            if pri_item.category is not Category.DUPLIKAT
            else Category.CUKUP
        )

        dup_item.category = target_cat
        dup_item.duplicate_of = None
        dup_item.excluded = False
        dup_item.reason = f"Dipilih pengguna sebagai foto utama (menggantikan {old_pri_path.name})"

        pri_item.category = Category.DUPLIKAT
        pri_item.duplicate_of = dup_item.path
        pri_item.reason = f"Foto kembar dari {dup_item.path.name} (diganti pengguna)"

        changed_rows = [dup_row, pri_row]
        for idx, other in enumerate(self._items):
            if idx not in (dup_row, pri_row) and other.duplicate_of == old_pri_path:
                other.duplicate_of = dup_item.path
                other.reason = f"Foto kembar dari {dup_item.path.name}"
                changed_rows.append(idx)

        self.dataChanged.emit(
            self.index(min(changed_rows), 0),
            self.index(max(changed_rows), 0),
            [self.ITEM_ROLE],
        )
        return True

    def set_excluded_for_rows(self, rows: list[int], excluded: bool) -> None:
        if not rows:
            return
        changed = False
        for r in rows:
            if 0 <= r < len(self._items) and self._items[r].excluded != excluded:
                self._items[r].excluded = excluded
                changed = True
        if changed:
            self.dataChanged.emit(
                self.index(min(rows), 0),
                self.index(max(rows), 0),
                [self.ITEM_ROLE],
            )


class CategoryFilterProxyModel(QSortFilterProxyModel):
    """Filters PhotoListModel by the active Category tab and supports sharpness sorting."""

    SORT_NAME = 0
    SORT_SHARP_DESC = 1
    SORT_SHARP_ASC = 2

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._category: Category | None = None
        self._sort_mode: int = self.SORT_NAME

    def set_category(self, category: Category | None) -> None:
        if hasattr(self, "beginFilterChange") and hasattr(self, "endFilterChange"):
            self.beginFilterChange()
            self._category = category
            self.endFilterChange()
        else:
            self._category = category
            self.invalidateFilter()

    def set_sort_mode(self, mode: int) -> None:
        self._sort_mode = mode
        self.invalidate()
        self.sort(0, Qt.SortOrder.AscendingOrder)

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if self._category is None:
            return True
        model = self.sourceModel()
        if model is None:
            return True
        idx = model.index(source_row, 0, source_parent)
        item = model.data(idx, PhotoListModel.ITEM_ROLE)
        return item is not None and item.category == self._category

    def lessThan(self, source_left: QModelIndex, source_right: QModelIndex) -> bool:
        model = self.sourceModel()
        if model is None:
            return False
        left_item: PhotoItem | None = model.data(source_left, PhotoListModel.ITEM_ROLE)
        right_item: PhotoItem | None = model.data(source_right, PhotoListModel.ITEM_ROLE)
        if left_item is None or right_item is None:
            return False

        if self._sort_mode == self.SORT_SHARP_DESC:
            if left_item.metrics.sharpness_ratio != right_item.metrics.sharpness_ratio:
                return left_item.metrics.sharpness_ratio > right_item.metrics.sharpness_ratio
        elif self._sort_mode == self.SORT_SHARP_ASC:
            if left_item.metrics.sharpness_ratio != right_item.metrics.sharpness_ratio:
                return left_item.metrics.sharpness_ratio < right_item.metrics.sharpness_ratio

        return left_item.path.name.lower() < right_item.path.name.lower()


class PhotoItemDelegate(QStyledItemDelegate):
    """Paints each virtualized photo card and handles exclude checkbox clicks."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.exclude_label: str = "Jangan ikut disalin"
        self.enabled_categories: set[Category] | None = None

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(CARD_W, CARD_H)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        item: PhotoItem | None = index.data(PhotoListModel.ITEM_ROLE)
        if item is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        inactive_cat = (
            self.enabled_categories is not None
            and not item.excluded
            and item.category not in self.enabled_categories
            and item.category is not Category.TIDAK_TERBACA
        )
        rect = option.rect.adjusted(4, 4, -4, -4)
        bg_color = QColor("#252B34") if (option.state & QStyle.StateFlag.State_MouseOver) else QColor("#1D2128")
        if item.excluded:
            border_color = QColor("#4C8BF5")
        elif inactive_cat:
            border_color = QColor("#F59E0B")
        else:
            border_color = QColor("#2D333E")

        painter.setBrush(bg_color)
        painter.setPen(QPen(border_color, 1.2))
        painter.drawRoundedRect(rect, 8, 8)

        # Thumbnail area
        thumb_rect = QRect(rect.left() + 8, rect.top() + 8, THUMB_W - 12, THUMB_H)
        painter.fillRect(thumb_rect, QColor("#111317"))
        pix: QPixmap | None = index.data(Qt.ItemDataRole.DecorationRole)
        if pix is not None and not pix.isNull():
            px = thumb_rect.left() + (thumb_rect.width() - pix.width()) // 2
            py = thumb_rect.top() + (thumb_rect.height() - pix.height()) // 2
            painter.drawPixmap(px, py, pix)
        else:
            painter.setPen(QColor("#7A8494"))
            painter.drawText(thumb_rect, Qt.AlignmentFlag.AlignCenter, "Tanpa Pratinjau")

        # +RAW / +XMP badge for photographer pairs
        if item.companion_files:
            badge_rect = QRect(thumb_rect.right() - 44, thumb_rect.top() + 6, 38, 18)
            painter.setBrush(QColor(17, 24, 39, 215))
            painter.setPen(QPen(QColor("#60A5FA"), 1))
            painter.drawRoundedRect(badge_rect, 4, 4)
            b_font = QFont(option.font)
            b_font.setBold(True)
            b_font.setPointSize(7)
            painter.setFont(b_font)
            painter.setPen(QColor("#93C5FD"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, "+RAW")

        # Badge kategori nonaktif: memberi tahu pengguna bahwa foto tidak ikut diproses
        if inactive_cat:
            warn_rect = QRect(thumb_rect.left() + 6, thumb_rect.top() + 6, 84, 18)
            painter.setBrush(QColor(69, 26, 3, 225))
            painter.setPen(QPen(QColor("#F59E0B"), 1))
            painter.drawRoundedRect(warn_rect, 4, 4)
            w_font = QFont(option.font)
            w_font.setBold(True)
            w_font.setPointSize(7)
            painter.setFont(w_font)
            painter.setPen(QColor("#FCD34D"))
            painter.drawText(warn_rect, Qt.AlignmentFlag.AlignCenter, "Tak Diproses")

        # Filename
        name_rect = QRect(rect.left() + 8, thumb_rect.bottom() + 6, rect.width() - 16, 20)
        font = QFont(option.font)
        font.setBold(True)
        font.setPointSize(9)
        painter.setFont(font)
        painter.setPen(QColor("#E6E8EB"))
        elided_name = painter.fontMetrics().elidedText(
            item.path.name, Qt.TextElideMode.ElideRight, name_rect.width()
        )
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_name)

        # Reason
        reason_rect = QRect(rect.left() + 8, name_rect.bottom() + 2, rect.width() - 16, 30)
        font.setBold(False)
        font.setPointSize(8)
        painter.setFont(font)
        painter.setPen(QColor("#9AA4B2"))
        elided_reason = painter.fontMetrics().elidedText(
            item.reason, Qt.TextElideMode.ElideRight, reason_rect.width()
        )
        painter.drawText(reason_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, elided_reason)

        # Exclude checkbox
        cb_rect = QRect(rect.left() + 8, rect.bottom() - 24, 16, 16)
        painter.setPen(QPen(QColor("#8AB4F8") if item.excluded else QColor("#5B6472"), 1.5))
        painter.setBrush(QColor("#3B82F6") if item.excluded else QColor("#16191E"))
        painter.drawRoundedRect(cb_rect, 3, 3)
        if item.excluded:
            painter.setPen(QPen(QColor("#FFFFFF"), 2))
            painter.drawLine(cb_rect.left() + 3, cb_rect.center().y(), cb_rect.center().x() - 1, cb_rect.bottom() - 3)
            painter.drawLine(cb_rect.center().x() - 1, cb_rect.bottom() - 3, cb_rect.right() - 3, cb_rect.top() + 4)

        lbl_rect = QRect(cb_rect.right() + 6, cb_rect.top() - 1, rect.width() - 36, 18)
        painter.setPen(QColor("#E6E8EB"))
        painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.exclude_label)

        painter.restore()

    def editorEvent(
        self,
        event: QEvent,
        model,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> bool:
        if event.type() == QEvent.Type.MouseButtonRelease and isinstance(event, QMouseEvent):
            rect = option.rect.adjusted(4, 4, -4, -4)
            checkbox_band = QRect(rect.left(), rect.bottom() - 32, rect.width(), 32)
            if checkbox_band.contains(event.position().toPoint()):
                proxy: CategoryFilterProxyModel = model  # type: ignore[assignment]
                src_idx = proxy.mapToSource(index)
                src_model: PhotoListModel = proxy.sourceModel()  # type: ignore[assignment]
                src_model.toggle_excluded(src_idx.row())
                return True
        return super().editorEvent(event, model, option, index)


class PreviewScreen(QWidget):
    back_requested = Signal()
    completed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[PhotoItem] = []
        self._config: ScanConfig | None = None
        self._tab_categories: list[Category] = []
        self._prompted_inactive_categories: set[Category] = set()
        self._progress_dialog: QProgressDialog | None = None
        self._organize_worker: OrganizeWorker | None = None
        QPixmapCache.setCacheLimit(65536)  # 64 MB
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)

        title = QLabel("Pratinjau Aman — Periksa Sebelum Merapikan")
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF;")
        subtitle = QLabel(
            "Belum ada foto yang diproses. Klik ganda foto untuk memperbesar detail fokus, atau centang kotak bawah pada foto untuk mengecualikan."
        )
        subtitle.setStyleSheet("color: #9AA4B2; font-size: 12px;")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        self.tab_bar = QTabBar()
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        layout.addWidget(self.tab_bar)

        # Toolbar: Sort + Bulk Exclude/Include + Export CSV/Lightroom
        tools_row = QHBoxLayout()
        tools_row.addWidget(QLabel("Urutkan:"))
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Nama File (A–Z)", CategoryFilterProxyModel.SORT_NAME)
        self.sort_combo.addItem("Ketajaman Tertinggi", CategoryFilterProxyModel.SORT_SHARP_DESC)
        self.sort_combo.addItem("Ketajaman Terendah", CategoryFilterProxyModel.SORT_SHARP_ASC)
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        tools_row.addWidget(self.sort_combo)

        self.exclude_tab_btn = QPushButton("Kecualikan Tab Ini")
        self.exclude_tab_btn.clicked.connect(lambda: self._set_current_tab_excluded(True))
        self.include_tab_btn = QPushButton("Sertakan Tab Ini")
        self.include_tab_btn.clicked.connect(lambda: self._set_current_tab_excluded(False))
        tools_row.addWidget(self.exclude_tab_btn)
        tools_row.addWidget(self.include_tab_btn)

        tools_row.addStretch(1)
        self.copy_lr_btn = QPushButton("Salin Daftar 'Bagus' (Lightroom)")
        self.copy_lr_btn.setToolTip(
            "Salin daftar nama file kategori Bagus (dipisah koma) untuk ditempel ke filter teks Adobe Lightroom / Capture One."
        )
        self.copy_lr_btn.clicked.connect(self._copy_lightroom_list)
        self.export_csv_btn = QPushButton("Ekspor CSV...")
        self.export_csv_btn.clicked.connect(self._export_csv)
        tools_row.addWidget(self.copy_lr_btn)
        tools_row.addWidget(self.export_csv_btn)
        layout.addLayout(tools_row)

        self.model = PhotoListModel(parent=self)
        self.proxy = CategoryFilterProxyModel(parent=self)
        self.proxy.setSourceModel(self.model)

        self.delegate = PhotoItemDelegate(self)
        self.list_view = QListView()
        self.list_view.setModel(self.proxy)
        self.list_view.setItemDelegate(self.delegate)
        self.list_view.setViewMode(QListView.ViewMode.IconMode)
        self.list_view.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setGridSize(QSize(CARD_W + 8, CARD_H + 8))
        self.list_view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list_view.setMovement(QListView.Movement.Static)
        self.list_view.setMouseTracking(True)
        self.list_view.doubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self.list_view, 1)

        bottom = QHBoxLayout()
        self.back_btn = QPushButton("Kembali")
        self.back_btn.clicked.connect(self.back_requested.emit)
        bottom.addWidget(self.back_btn)

        bottom.addStretch(1)
        self.summary_label = QLabel("")
        self.summary_label.setStyleSheet("color: #9AA4B2;")
        bottom.addWidget(self.summary_label)

        self.confirm_btn = QPushButton("Rapikan Sekarang")
        self.confirm_btn.setObjectName("primaryButton")
        self.confirm_btn.clicked.connect(self._on_confirm)
        bottom.addWidget(self.confirm_btn)
        layout.addLayout(bottom)

    def load_results(self, items: list[PhotoItem], config: ScanConfig) -> None:
        self._items = items
        self._config = config
        self._tab_categories.clear()
        self._prompted_inactive_categories.clear()

        self.delegate.exclude_label = (
            "Jangan ikut dipindah"
            if config.action_mode is FileActionMode.MOVE
            else "Jangan ikut disalin"
        )
        self.delegate.enabled_categories = config.enabled_categories
        self.model.set_enabled_categories(config.enabled_categories)

        while self.tab_bar.count() > 0:
            self.tab_bar.removeTab(0)

        counts: dict[Category, int] = {cat: 0 for cat in Category}
        for it in items:
            counts[it.category] += 1

        for cat in Category:
            # Selalu tampilkan tab Tidak Terbaca bila ada file bermasalah agar tidak tersembunyi
            show_tab = (cat in config.enabled_categories) or (
                cat is Category.TIDAK_TERBACA and counts[cat] > 0
            )
            if not show_tab:
                continue
            self._tab_categories.append(cat)
            self.tab_bar.addTab(f"{cat.value} ({counts[cat]})")

        self.model.set_items(items)
        self.proxy.set_sort_mode(self.sort_combo.currentData())
        if self._tab_categories:
            self.proxy.set_category(self._tab_categories[0])

        raw_pairs = sum(1 for it in items if it.companion_files)
        raw_text = f" | Pasangan RAW/XMP: {raw_pairs:,}" if raw_pairs else ""
        self.summary_label.setText(
            f"Total: {len(items):,} foto{raw_text} | Aksi: {config.action_mode.value}"
        )

    def _refresh_tab_counts(self) -> None:
        counts: dict[Category, int] = {cat: 0 for cat in Category}
        for it in self._items:
            counts[it.category] += 1

        # Tambahkan tab jika pengguna memindahkan foto ke kategori yang sebelumnya tersembunyi
        for cat in Category:
            if counts[cat] > 0 and cat not in self._tab_categories:
                self._tab_categories.append(cat)
                self.tab_bar.addTab(f"{cat.value} ({counts[cat]})")

        for idx, cat in enumerate(self._tab_categories):
            self.tab_bar.setTabText(idx, f"{cat.value} ({counts[cat]})")

    def _on_tab_changed(self, index: int) -> None:
        if 0 <= index < len(self._tab_categories):
            self.proxy.set_category(self._tab_categories[index])

    def _on_sort_changed(self, _index: int) -> None:
        self.proxy.set_sort_mode(self.sort_combo.currentData())

    def _set_current_tab_excluded(self, excluded: bool) -> None:
        rows: list[int] = []
        for p_row in range(self.proxy.rowCount()):
            src_idx = self.proxy.mapToSource(self.proxy.index(p_row, 0))
            rows.append(src_idx.row())
        self.model.set_excluded_for_rows(rows, excluded)

    def _on_inactive_category_assigned(self, cat: Category) -> bool:
        if self._config is None or cat in self._config.enabled_categories:
            return True
        if cat in self._prompted_inactive_categories:
            return False
        self._prompted_inactive_categories.add(cat)
        reply = QMessageBox.question(
            self,
            "Kategori Tidak Dicentang",
            f"Kategori '{cat.value}' saat ini tidak dicentang di Pengaturan, "
            "sehingga foto di kategori ini tidak akan disalin/dipindah.\n\n"
            f"Aktifkan kategori '{cat.value}' untuk sesi ini?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._config.enabled_categories.add(cat)
            self.model.set_enabled_categories(self._config.enabled_categories)
            self.delegate.enabled_categories = self._config.enabled_categories
            self.list_view.viewport().update()
            return True
        return False

    def create_detail_dialog(self, source_rows: list[int], current_pos: int) -> PhotoDetailDialog:
        enabled = self._config.enabled_categories if self._config is not None else None
        return PhotoDetailDialog(
            model=self.model,
            source_rows=source_rows,
            current_pos=current_pos,
            exclude_label=self.delegate.exclude_label,
            on_item_changed=self._refresh_tab_counts,
            parent=self,
            enabled_categories=enabled,
            on_inactive_category=self._on_inactive_category_assigned,
        )

    def _on_item_double_clicked(self, proxy_index: QModelIndex) -> None:
        if not proxy_index.isValid():
            return
        src_idx = self.proxy.mapToSource(proxy_index)
        clicked_item: PhotoItem | None = self.model.data(src_idx, PhotoListModel.ITEM_ROLE)
        if clicked_item is None:
            return

        if (
            clicked_item.category is Category.DUPLIKAT
            and self.model.find_row_by_path(clicked_item.duplicate_of) is not None
        ):
            cmp_dlg = DuplicateCompareDialog(
                model=self.model,
                dup_row=src_idx.row(),
                exclude_label=self.delegate.exclude_label,
                on_item_changed=self._refresh_tab_counts,
                parent=self,
            )
            cmp_dlg.exec()
            self._refresh_tab_counts()
            return

        source_rows = [
            self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            for r in range(self.proxy.rowCount())
        ]
        if not source_rows:
            return
        dlg = self.create_detail_dialog(source_rows, proxy_index.row())
        dlg.exec()
        self._refresh_tab_counts()

    def _copy_lightroom_list(self) -> None:
        keepers = [
            it.path.stem
            for it in self._items
            if it.category is Category.BAGUS and not it.excluded
        ]
        if not keepers:
            QMessageBox.information(
                self,
                "Daftar Kosong",
                "Tidak ada foto aktif di kategori 'Bagus' untuk disalin.",
            )
            return
        clipboard = QGuiApplication.clipboard()
        clipboard.setText(", ".join(keepers))
        QMessageBox.information(
            self,
            "Tersalin ke Clipboard",
            f"{len(keepers):,} nama file kategori 'Bagus' telah disalin.\n"
            "Tempelkan langsung ke kolom pencarian Library Filter (Text -> Filename) di Lightroom / Capture One.",
        )

    def _export_csv(self) -> None:
        default_dir = str(self._config.output_dir) if self._config else ""
        out_file, _ = QFileDialog.getSaveFileName(
            self,
            "Simpan Laporan Pemilahan CSV",
            str(Path(default_dir) / "laporan_pemilahan.csv") if default_dir else "laporan_pemilahan.csv",
            "CSV Files (*.csv)",
        )
        if not out_file:
            return
        try:
            with Path(out_file).open("w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Nama File",
                    "Path Lengkap",
                    "Kategori",
                    "Dikecualikan",
                    "Resolusi",
                    "Skor Ketajaman",
                    "Pencahayaan",
                    "Kontras",
                    "Pendamping RAW/XMP",
                    "Alasan",
                ])
                for it in self._items:
                    m = it.metrics
                    writer.writerow([
                        it.path.name,
                        str(it.path),
                        it.category.value,
                        "Ya" if it.excluded else "Tidak",
                        f"{m.width}x{m.height}",
                        f"{m.sharpness_ratio:.2f}",
                        f"{m.brightness_mean:.1f}",
                        f"{m.contrast_std:.1f}",
                        ";".join(c.name for c in it.companion_files),
                        it.reason,
                    ])
            QMessageBox.information(
                self,
                "Ekspor Berhasil",
                f"Laporan CSV berhasil disimpan ke:\n{out_file}",
            )
        except OSError as exc:
            QMessageBox.critical(self, "Gagal Menyimpan CSV", str(exc))

    def _check_disk_space(self) -> bool:
        if self._config is None:
            return True

        # Mode Pindahkan pada drive yang sama tidak butuh ruang ekstra besar
        same_drive_move = False
        if self._config.action_mode is FileActionMode.MOVE:
            try:
                src_drive = self._config.source_dir.resolve().drive.lower()
                probe_out = self._config.output_dir
                while not probe_out.exists() and probe_out.parent != probe_out:
                    probe_out = probe_out.parent
                dst_drive = probe_out.resolve().drive.lower()
                if src_drive and src_drive == dst_drive:
                    same_drive_move = True
            except OSError:
                same_drive_move = False

        if same_drive_move:
            return True

        needed = estimate_payload_bytes(
            self._items,
            self._config.enabled_categories,
            include_raw_sidecars=self._config.include_raw_sidecars,
        )
        try:
            probe = self._config.output_dir
            while not probe.exists() and probe.parent != probe:
                probe = probe.parent
            free_bytes = shutil.disk_usage(probe).free
        except OSError:
            return True

        warning = space_warning_message(needed, free_bytes, self._config.output_dir)
        if warning is not None:
            QMessageBox.warning(self, "Ruang Penyimpanan Tidak Cukup", warning)
            return False
        return True

    def _on_confirm(self) -> None:
        if self._config is None or self._organize_worker is not None:
            return

        active_count = sum(
            1
            for it in self._items
            if not it.excluded and it.category in self._config.enabled_categories
        )
        if active_count == 0:
            inactive_count = sum(
                1
                for it in self._items
                if (
                    not it.excluded
                    and it.category not in self._config.enabled_categories
                    and it.category is not Category.TIDAK_TERBACA
                )
            )
            if inactive_count > 0:
                msg = (
                    f"Tidak ada foto di kategori yang dicentang untuk diproses.\n"
                    f"{inactive_count:,} foto berada di kategori yang tidak dicentang di Pengaturan."
                )
            else:
                msg = "Semua foto dikecualikan atau tidak ada foto untuk dirapikan."
            QMessageBox.information(self, "Tidak Ada Foto", msg)
            return

        if not self._check_disk_space():
            return

        reply = QMessageBox.question(
            self,
            "Konfirmasi",
            build_confirm_message(self._items, self._config),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.confirm_btn.setEnabled(False)
        dlg = QProgressDialog("Merapikan foto...", "Batalkan", 0, active_count, self)
        dlg.setWindowTitle("Proses Merapikan")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        self._progress_dialog = dlg

        worker = OrganizeWorker(self._items, self._config)
        dlg.canceled.connect(worker.cancel)
        worker.signals.progress.connect(self._on_organize_progress)
        worker.signals.finished.connect(self._on_organize_finished)
        worker.signals.error.connect(self._on_organize_error)
        self._organize_worker = worker
        QThreadPool.globalInstance().start(worker)

    def _on_organize_progress(self, done: int, total: int, filename: str) -> None:
        if self._progress_dialog is not None:
            self._progress_dialog.setMaximum(total)
            self._progress_dialog.setValue(done)
            self._progress_dialog.setLabelText(f"Memproses {done:,} dari {total:,}: {filename}")

    def _show_completion_dialog(
        self,
        title: str,
        text: str,
        icon: QMessageBox.Icon = QMessageBox.Icon.Information,
    ) -> None:
        box = QMessageBox(self)
        box.setIcon(icon)
        box.setWindowTitle(title)
        box.setText(text)
        open_btn = box.addButton("Buka Folder Hasil", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Tutup", QMessageBox.ButtonRole.AcceptRole)
        box.exec()
        if box.clickedButton() == open_btn and self._config is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._config.output_dir)))

    def _on_organize_finished(
        self,
        success: int,
        errors: int,
        log_path: str,
        cancelled: bool,
        remaining: int,
        status: dict[str, object] | None = None,
    ) -> None:
        self._organize_worker = None
        if self._progress_dialog is not None:
            self._progress_dialog.close()
            self._progress_dialog = None
        self.confirm_btn.setEnabled(True)

        info = status or {}
        companion_errors = int(info.get("companion_errors", 0) or 0)
        companion_failed = list(info.get("companion_failed", []) or [])
        companion_left = list(info.get("companion_left_in_source", []) or [])
        missing_count = int(info.get("missing_count", 0) or 0)
        missing_files = list(info.get("missing_files", []) or [])
        has_journal = bool(log_path) and Path(log_path).exists()

        lines: list[str] = []
        if cancelled:
            lines.append(
                f"Dihentikan: {success:,} foto sudah dipindah/salin, {remaining:,} belum diproses."
            )
        else:
            lines.append(f"Berhasil merapikan {success:,} foto ({errors} gagal).")

        if companion_errors > 0:
            preview = ", ".join(f"{name}: {reason}" for name, reason in companion_failed[:3])
            more = f" (+{companion_errors - 3} lainnya)" if companion_errors > 3 else ""
            lines.append(f"{companion_errors:,} file pendamping GAGAL ({preview}{more}).")
            if companion_left or (
                self._config is not None and self._config.action_mode is FileActionMode.MOVE
            ):
                lines.append(
                    "PERINGATAN: RAW tertinggal di folder sumber sementara foto pasangannya sudah "
                    "dipindahkan. Gunakan 'Batalkan Perubahan Terakhir (Undo)' di Pengaturan Lanjutan."
                )

        if missing_count > 0:
            preview_m = ", ".join(str(name) for name in missing_files[:3])
            more_m = f" (+{missing_count - 3} lainnya)" if missing_count > 3 else ""
            lines.append(
                f"{missing_count:,} file hilang sebelum diproses ({preview_m}{more_m})."
            )

        if has_journal:
            lines.append(
                "Jika ingin membatalkan, gunakan tombol 'Batalkan Perubahan Terakhir (Undo)' "
                "di Pengaturan Lanjutan."
            )
            lines.append(f"Log: {log_path}")
        else:
            lines.append("Tidak ada perubahan file.")

        icon = (
            QMessageBox.Icon.Warning
            if (errors > 0 or companion_errors > 0 or missing_count > 0)
            else QMessageBox.Icon.Information
        )
        title = "Dibatalkan" if cancelled else "Selesai"
        self._show_completion_dialog(title, "\n\n".join(lines), icon=icon)
        if not cancelled:
            self.completed.emit()

    def _on_organize_error(self, message: str) -> None:
        self._organize_worker = None
        if self._progress_dialog is not None:
            self._progress_dialog.close()
            self._progress_dialog = None
        self.confirm_btn.setEnabled(True)
        QMessageBox.critical(self, "Terjadi Kesalahan", f"Gagal merapikan foto:\n{message}")
