"""PyInstaller build script for Fiso — Pemilah Foto Otomatis."""

from __future__ import annotations

import os
from pathlib import Path

import PyInstaller.__main__

from tools.make_icon import generate_app_icon

ROOT_DIR = Path(__file__).resolve().parent
ICON_PATH = ROOT_DIR / "assets" / "app.ico"
if not ICON_PATH.exists():
    generate_app_icon(ICON_PATH)

DATA_SEP = ";" if os.name == "nt" else ":"

PyInstaller.__main__.run([
    "main.py",
    "--name=Fiso",
    "--onefile",
    "--windowed",
    "--noconfirm",
    "--clean",
    "--icon=assets/app.ico",
    "--version-file=assets/version_info.txt",
    f"--add-data=assets/app.ico{DATA_SEP}assets",
    "--collect-all=pillow_heif",
])
