"""Generator ikon aplikasi Fiso — Pemilah Foto Otomatis (assets/app.ico) menggunakan Pillow."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent


def generate_app_icon(out_path: Path | None = None) -> Path:
    """Bangkitkan ikon aplikasi bertema kamera/foto beresolusi ganda (.ico)."""
    target = out_path or (ROOT_DIR / "assets" / "app.ico")
    target.parent.mkdir(parents=True, exist_ok=True)

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Latar belakang kartu gelap membulat dengan aksen biru bersih (anti-slop)
    draw.rounded_rectangle([12, 12, 244, 244], radius=52, fill=(17, 24, 39, 255), outline=(37, 99, 235, 255), width=8)

    # Bingkai foto / viewfinder
    draw.rounded_rectangle([46, 60, 210, 196], radius=22, fill=(30, 41, 59, 255), outline=(96, 165, 250, 255), width=6)

    # Lensa tengah
    draw.ellipse([86, 86, 170, 170], fill=(37, 99, 235, 255), outline=(219, 234, 254, 255), width=6)
    draw.ellipse([108, 108, 148, 148], fill=(15, 23, 42, 255))
    draw.ellipse([116, 114, 128, 126], fill=(191, 219, 254, 230))

    # Lencana centang hijau kecil (melambangkan pemilahan foto bagus)
    draw.ellipse([174, 158, 224, 208], fill=(16, 185, 129, 255), outline=(17, 24, 39, 255), width=5)
    draw.line([(189, 184), (197, 192), (211, 174)], fill=(255, 255, 255, 255), width=6, joint="curve")

    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(target, format="ICO", sizes=sizes)
    return target


if __name__ == "__main__":
    p = generate_app_icon()
    print(f"Ikon berhasil dibuat: {p}")
