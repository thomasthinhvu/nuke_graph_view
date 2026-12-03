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

import functools
from pathlib import Path

from nkview.qt import QtGui

_ICONS_DIR = Path(__file__).resolve().parent
_NUKE_TYPES_DIR = _ICONS_DIR / "nuke_types"


def appIconPath() -> str:
    """Return filesystem path to the main application icon."""
    return str(_ICONS_DIR / "nuke.png")


@functools.lru_cache(maxsize=1)
def appIcon() -> QtGui.QIcon:
    """Return cached QIcon for the application."""
    path = _ICONS_DIR / "nuke.png"
    return QtGui.QIcon(str(path)) if path.is_file() else QtGui.QIcon()


@functools.lru_cache(maxsize=256)
def nodeIcon(class_name: str) -> QtGui.QIcon:
    """Return cached QIcon for a Nuke node class from filesystem."""
    icon_file = _NUKE_TYPES_DIR / f"{class_name}.png"
    if icon_file.is_file():
        return QtGui.QIcon(str(icon_file))
    return QtGui.QIcon()
