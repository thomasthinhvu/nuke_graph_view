#!/usr/bin/env python3
"""Build a standalone native portable binary (no Python required) using PyInstaller."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tarfile
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent


def _png_to_ico(png_path: Path, ico_path: Path) -> Path:
    """Wrap a PNG image in a standard Windows .ico container without requiring Pillow."""
    png_data = png_path.read_bytes()
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png_data), 22)
    ico_path.write_bytes(header + entry + png_data)
    return ico_path


def build_binary(dist_root: Path, archive: bool = False) -> Path:
    system = platform.system()
    os_tag = {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}.get(system, system)
    out_dir = dist_root / f"NkView-{os_tag}"
    work_dir = REPO_ROOT / "build" / f"pyinstaller_{os_tag}"
    spec_dir = REPO_ROOT / "build" / "specs"
    spec_dir.mkdir(parents=True, exist_ok=True)

    if out_dir.exists():
        shutil.rmtree(out_dir)

    icons_src = REPO_ROOT / "nkview" / "nkview" / "icons"
    sep = ";" if system == "Windows" else ":"
    icon_file = icons_src / "nuke.png"
    icon_args: list[str] = []
    if system == "Windows" and icon_file.is_file():
        ico_file = _png_to_ico(icon_file, spec_dir / "nuke.ico")
        icon_args = ["--icon", str(ico_file)]
    elif system == "Darwin" and icon_file.is_file():
        icon_args = ["--icon", str(icon_file)]

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        "NkView",
        "--distpath",
        str(out_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(spec_dir),
        "--paths",
        str(REPO_ROOT / "nk_parser"),
        "--paths",
        str(REPO_ROOT / "nkview"),
        "--add-data",
        f"{icons_src}{sep}nkview/icons",
        "--hidden-import",
        "nuke_parser",
        "--hidden-import",
        "nkview",
        "--hidden-import",
        "networkx",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PyQt5",
        "--exclude-module",
        "PyQt6",
        "--exclude-module",
        "PySide2",
        *icon_args,
        str(REPO_ROOT / "run.py"),
    ]

    subprocess.run(cmd, check=True, cwd=str(REPO_ROOT))

    # Place .portable marker & sample scenes alongside the built app.
    app_folder = out_dir / "NkView"
    target_root = app_folder if app_folder.is_dir() else out_dir
    (target_root / ".portable").write_text("NkView Portable Mode\n", encoding="utf-8")
    (target_root / "portable_data").mkdir(exist_ok=True)

    scenes_src = REPO_ROOT / "test_scenes"
    if scenes_src.is_dir():
        shutil.copytree(scenes_src, target_root / "test_scenes", dirs_exist_ok=True)

    if archive:
        if system == "Linux":
            archive_path = dist_root / f"NkView-{os_tag}-x64.tar.gz"
            with tarfile.open(archive_path, "w:gz") as tf:
                tf.add(target_root, arcname=f"NkView-{os_tag}")
        else:
            archive_path = dist_root / f"NkView-{os_tag}.zip"
            if archive_path.exists():
                archive_path.unlink()
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for root, _, files in os.walk(out_dir):
                    for fname in files:
                        fpath = Path(root) / fname
                        arcname = Path(f"NkView-{os_tag}") / fpath.relative_to(out_dir)
                        zf.write(fpath, arcname)
        print(f"Created binary archive: {archive_path}")
        return archive_path

    print(f"Created standalone binary in: {out_dir}")
    return out_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Build standalone native NkView binary.")
    parser.add_argument("--out", default=str(REPO_ROOT / "dist"), help="Output directory")
    parser.add_argument("--archive", action="store_true", help="Package output into zip/tar.gz")
    args = parser.parse_args()
    build_binary(Path(args.out), archive=args.archive)


if __name__ == "__main__":
    main()
