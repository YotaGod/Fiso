"""Shared synthetic image & EXIF fixtures for pytest."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

import pytest
from PIL import Image, ImageDraw, ImageFilter

# Uji UI berjalan tanpa jendela (aman di mesin tanpa layar / CI).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


@pytest.fixture
def make_image():
    """Factory fixture to create synthetic JPEG/PNG images with optional EXIF."""

    def _factory(
        path: Path,
        size: tuple[int, int] = (400, 300),
        fmt: str = "JPEG",
        sharp: bool = True,
        exif_ifd0: Optional[dict[int, object]] = None,
        exif_subifd: Optional[dict[int, object]] = None,
    ) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGB", size, color=(40, 80, 120))
        draw = ImageDraw.Draw(img)
        w, h = size
        for i in range(0, w, 32):
            draw.line([(i, 0), (i, h)], fill=(230, 230, 230), width=2)
        draw.rectangle([w // 4, h // 4, (3 * w) // 4, (3 * h) // 4], fill=(220, 160, 40))

        if not sharp:
            img = img.filter(ImageFilter.GaussianBlur(radius=6))

        save_kwargs: dict[str, object] = {}
        if fmt.upper() == "JPEG":
            save_kwargs["quality"] = 95

        if exif_ifd0 or exif_subifd:
            ex = img.getexif()
            if exif_ifd0:
                for k, v in exif_ifd0.items():
                    ex[k] = v
            if exif_subifd:
                ex[0x8769] = exif_subifd
            save_kwargs["exif"] = ex.tobytes()

        img.save(path, format=fmt, **save_kwargs)
        return path

    return _factory
