# Copyright (C) 2024  Max Wiklund
# Modified (C) 2026  thomasthinhvu
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
from __future__ import annotations

import copy
import json
import logging
import os
import platform
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

from nkview.qt import QtCore, QtWidgets

LOG = logging.getLogger(__name__)

_MAX_COUNT = 20
_FORCE_PORTABLE: bool = False


def getAppRoot() -> str:
    """Return the directory containing the running executable or launcher."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return str(Path(__file__).resolve().parents[2])


def setPortableMode(enabled: bool) -> None:
    """Explicitly enable or disable portable config storage."""
    global _FORCE_PORTABLE
    _FORCE_PORTABLE = bool(enabled)


def isPortableMode() -> bool:
    """Return True when running in portable mode (local config next to app)."""
    if _FORCE_PORTABLE or os.getenv("NKVIEW_PORTABLE") == "1":
        return True
    app_root = getAppRoot()
    return os.path.exists(os.path.join(app_root, ".portable")) or os.path.isdir(
        os.path.join(app_root, "portable_data")
    )


def getConfigDir() -> str:
    """Return cross-platform per-user or portable configuration directory for nkview."""
    if isPortableMode():
        return os.path.join(getAppRoot(), "portable_data")
    system = platform.system()
    if system == "Windows":
        base = os.getenv("APPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Roaming"
        )
        return os.path.join(base, "nkview")
    if system == "Darwin":
        return os.path.join(
            os.path.expanduser("~"), "Library", "Application Support", "nkview"
        )
    xdg = os.getenv("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return os.path.join(xdg, "nkview")


def getSettingsPath() -> str:
    return os.path.join(getConfigDir(), "settings.json")


def _loadSettings() -> Dict[str, Any]:
    path = getSettingsPath()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _saveSettings(data: Dict[str, Any]) -> None:
    config_dir = getConfigDir()
    try:
        os.makedirs(config_dir, exist_ok=True)
        with open(getSettingsPath(), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)
    except OSError as exc:
        LOG.error("Failed to save settings: %s", exc)


def addRecentlyOpened(file_path: str) -> None:
    """Add file to recently opened files."""
    config_data = _loadSettings()
    file_paths = config_data.get("recently_opened", [])
    if not isinstance(file_paths, list):
        file_paths = []

    if file_path in file_paths:
        file_paths.remove(file_path)

    file_paths.insert(0, file_path)
    config_data["recently_opened"] = file_paths[:_MAX_COUNT]
    _saveSettings(config_data)


def recentlyOpened() -> List[str]:
    """Get list of recently opened files."""
    return copy.deepcopy(_loadSettings().get("recently_opened", []))


class WaitCursorContext(object):
    """Qt working cursor context."""

    def __enter__(self) -> WaitCursorContext:
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        QtWidgets.QApplication.restoreOverrideCursor()


def qt_cursor(func: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator to show wait cursor during function execution."""

    def wrapper(*args, **kwargs) -> Any:
        with WaitCursorContext():
            return func(*args, **kwargs)

    return wrapper
