"""Uji aset ikon, versi .exe, dan konfigurasi PyInstaller (Tugas 5)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent


def test_assets_icon_dan_version_info_tersedia() -> None:
    ico_path = ROOT_DIR / "assets" / "app.ico"
    ver_path = ROOT_DIR / "assets" / "version_info.txt"

    assert ico_path.exists(), "assets/app.ico belum dibuat"
    assert ver_path.exists(), "assets/version_info.txt belum dibuat"

    with Image.open(ico_path) as ico:
        assert ico.format == "ICO"
        sizes = ico.info.get("sizes", set())
        assert (32, 32) in sizes or ico.size[0] >= 32

    ver_text = ver_path.read_text(encoding="utf-8")
    assert "Fiso" in ver_text
    assert "Fiso.exe" in ver_text


def test_build_exe_memasang_ikon_dan_versi_serta_pillow_heif() -> None:
    build_src = (ROOT_DIR / "build_exe.py").read_text(encoding="utf-8")
    assert "--name=Fiso" in build_src
    assert "--icon=" in build_src
    assert "assets/app.ico" in build_src
    assert "--version-file=" in build_src
    assert "assets/version_info.txt" in build_src
    assert "--collect-all=pillow_heif" in build_src


def test_main_memasang_window_icon() -> None:
    main_src = (ROOT_DIR / "main.py").read_text(encoding="utf-8")
    assert 'setApplicationName("Fiso")' in main_src
    assert "setWindowIcon" in main_src
    assert "app.ico" in main_src
