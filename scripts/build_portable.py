#!/usr/bin/env python3
"""Build a universal cross-platform (Windows, macOS, Linux) portable NkView bundle."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import stat
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent

WIN_LAUNCHER = """@echo off
setlocal
cd /d "%~dp0"
set NKVIEW_PORTABLE=1

if exist ".venv_win\\Scripts\\pythonw.exe" (
    start "" ".venv_win\\Scripts\\pythonw.exe" run.py --portable %*
    exit /b 0
)

where python >nul 2>&1
if errorlevel 1 (
    echo [NkView] Python 3.9+ was not found in PATH.
    echo Please install Python from https://www.python.org/downloads/
    pause
    exit /b 1
)

python -c "import PySide6, networkx" >nul 2>&1
if errorlevel 1 (
    echo [NkView] First-time setup: creating local portable venv...
    python -m venv .venv_win
    ".venv_win\\Scripts\\python.exe" -m pip install --upgrade pip
    ".venv_win\\Scripts\\pip.exe" install PySide6 networkx
    start "" ".venv_win\\Scripts\\pythonw.exe" run.py --portable %*
    exit /b 0
)

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw run.py --portable %*
) else (
    python run.py --portable %*
)
"""

MAC_LAUNCHER = """#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export NKVIEW_PORTABLE=1

if [ -x ".venv_mac/bin/python" ]; then
    exec ".venv_mac/bin/python" run.py --portable "$@"
fi

PY_BIN="$(command -v python3 || true)"
if [ -z "$PY_BIN" ]; then
    echo "[NkView] Python 3.9+ not found. Install via https://www.python.org/ or brew install python"
    exit 1
fi

if ! "$PY_BIN" -c "import PySide6, networkx" >/dev/null 2>&1; then
    echo "[NkView] First-time setup: creating local portable venv..."
    "$PY_BIN" -m venv .venv_mac
    ".venv_mac/bin/python" -m pip install --upgrade pip
    ".venv_mac/bin/pip" install PySide6 networkx
    exec ".venv_mac/bin/python" run.py --portable "$@"
fi

exec "$PY_BIN" run.py --portable "$@"
"""

LINUX_LAUNCHER = """#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export NKVIEW_PORTABLE=1

if [ -x ".venv_linux/bin/python" ]; then
    exec ".venv_linux/bin/python" run.py --portable "$@"
fi

PY_BIN="$(command -v python3 || true)"
if [ -z "$PY_BIN" ]; then
    echo "[NkView] Python 3.9+ not found. Please install python3 and python3-venv."
    exit 1
fi

if ! "$PY_BIN" -c "import PySide6, networkx" >/dev/null 2>&1; then
    echo "[NkView] First-time setup: creating local portable venv..."
    "$PY_BIN" -m venv .venv_linux
    ".venv_linux/bin/python" -m pip install --upgrade pip
    ".venv_linux/bin/pip" install PySide6 networkx
    exec ".venv_linux/bin/python" run.py --portable "$@"
fi

exec "$PY_BIN" run.py --portable "$@"
"""


def _ignore_pycache(_dir: str, names: list[str]) -> list[str]:
    return [n for n in names if n in ("__pycache__", ".pytest_cache", "*.pyc", "*.pyo")]


def build_portable(output_dir: Path, create_zip: bool = True) -> tuple[Path, Path | None]:
    bundle_dir = output_dir / "NkView-Portable"
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)

    # Copy packages, launcher, sample scenes, and docs.
    for rel_dir in ("nk_parser", "nkview", "test_scenes"):
        src = REPO_ROOT / rel_dir
        if src.is_dir():
            shutil.copytree(src, bundle_dir / rel_dir, ignore=_ignore_pycache)

    for rel_file in ("run.py", "LICENSE", "README.md", "README.vi.md", "VERSION", "pyproject.toml"):
        src = REPO_ROOT / rel_file
        if src.is_file():
            shutil.copy2(src, bundle_dir / rel_file)

    # Create portable markers.
    (bundle_dir / ".portable").write_text("NkView Portable Mode\n", encoding="utf-8")
    (bundle_dir / "portable_data").mkdir(exist_ok=True)

    # Write OS-native launchers with exact line endings.
    bat_path = bundle_dir / "NkView.bat"
    bat_path.write_bytes(WIN_LAUNCHER.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))

    mac_path = bundle_dir / "NkView.command"
    mac_path.write_bytes(MAC_LAUNCHER.replace("\r\n", "\n").encode("utf-8"))

    linux_path = bundle_dir / "NkView.sh"
    linux_path.write_bytes(LINUX_LAUNCHER.replace("\r\n", "\n").encode("utf-8"))

    for script_path in (mac_path, linux_path):
        try:
            mode = script_path.stat().st_mode
            script_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except OSError:
            pass

    zip_path: Path | None = None
    if create_zip:
        zip_path = output_dir / "NkView-Portable-AllOS.zip"
        if zip_path.exists():
            zip_path.unlink()
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for root, _, files in os.walk(bundle_dir):
                for fname in sorted(files):
                    fpath = Path(root) / fname
                    arcname = Path("NkView-Portable") / fpath.relative_to(bundle_dir)
                    zinfo = zipfile.ZipInfo.from_file(fpath, str(arcname))
                    # Ensure Unix executable bit is preserved in zip for .command/.sh/run.py
                    if fname.endswith((".command", ".sh")) or fname == "run.py":
                        zinfo.external_attr = (0o755 & 0xFFFF) << 16
                    else:
                        zinfo.external_attr = (0o644 & 0xFFFF) << 16
                    with open(fpath, "rb") as fh:
                        zf.writestr(zinfo, fh.read())

    return bundle_dir, zip_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build universal all-OS portable NkView bundle.")
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "dist"),
        help="Output directory (default: ./dist)",
    )
    parser.add_argument("--no-zip", action="store_true", help="Skip creating .zip archive")
    args = parser.parse_args()

    bundle_dir, zip_path = build_portable(Path(args.out), create_zip=not args.no_zip)
    print(f"Portable folder: {bundle_dir}")
    if zip_path:
        print(f"Portable archive: {zip_path}")


if __name__ == "__main__":
    main()
