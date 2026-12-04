from __future__ import annotations

import os
import sys
from pathlib import Path
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "nk_parser"))
sys.path.insert(0, str(REPO_ROOT / "nkview"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from nkview import utils
from build_portable import build_portable


def test_portable_config_dir(tmp_path: Path, monkeypatch) -> None:
    utils.setPortableMode(False)
    monkeypatch.setenv("NKVIEW_PORTABLE", "1")
    monkeypatch.setattr(utils, "getAppRoot", lambda: str(tmp_path))

    assert utils.isPortableMode() is True
    assert Path(utils.getConfigDir()) == tmp_path / "portable_data"

    utils.addRecentlyOpened("/tmp/example.nk")
    settings_file = tmp_path / "portable_data" / "settings.json"
    assert settings_file.is_file()
    assert utils.recentlyOpened() == ["/tmp/example.nk"]


def test_build_portable_all_os_bundle(tmp_path: Path) -> None:
    bundle_dir, zip_path = build_portable(tmp_path, create_zip=True)
    assert bundle_dir.is_dir()
    assert zip_path is not None and zip_path.is_file()

    for expected in (
        ".portable",
        "portable_data",
        "run.py",
        "NkView.bat",
        "NkView.command",
        "NkView.sh",
        "nk_parser/nuke_parser/parser.py",
        "nkview/nkview/app.py",
    ):
        assert (bundle_dir / expected).exists(), f"Missing {expected}"

    # Verify Unix scripts use LF line endings and executable permissions in zip.
    assert b"\r\n" not in (bundle_dir / "NkView.sh").read_bytes()
    assert b"\r\n" not in (bundle_dir / "NkView.command").read_bytes()

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "NkView-Portable/NkView.bat" in names
        assert "NkView-Portable/NkView.command" in names
        assert "NkView-Portable/NkView.sh" in names
        sh_info = zf.getinfo("NkView-Portable/NkView.sh")
        assert (sh_info.external_attr >> 16) & 0o111
