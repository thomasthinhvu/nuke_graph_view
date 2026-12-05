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

import platform
from typing import Tuple

PYSIDE6 = False
PYSIDE2 = False
PYQT6 = False
PYQT5 = False

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Signal
    from PySide6.QtGui import QAction, QUndoCommand, QUndoGroup, QUndoStack

    PYSIDE6 = True
except ImportError:
    try:
        from PySide2 import QtCore, QtGui, QtWidgets
        from PySide2.QtCore import Signal
        from PySide2.QtWidgets import QAction, QUndoCommand, QUndoGroup, QUndoStack

        PYSIDE2 = True
    except ImportError:
        try:
            from PyQt6 import QtCore, QtGui, QtWidgets
            from PyQt6.QtCore import pyqtSignal as Signal
            from PyQt6.QtGui import QAction, QUndoCommand, QUndoGroup, QUndoStack

            PYQT6 = True
        except ImportError:
            from PyQt5 import QtCore, QtGui, QtWidgets
            from PyQt5.QtCore import pyqtSignal as Signal
            from PyQt5.QtWidgets import QAction, QUndoCommand, QUndoGroup, QUndoStack

            PYQT5 = True


# Ensure consistent exec() and Signal/QAction across Qt5 and Qt6 bindings.
if not hasattr(QtWidgets, "QAction"):
    QtWidgets.QAction = QAction
if not hasattr(QtGui, "QUndoCommand"):
    QtGui.QUndoCommand = QUndoCommand
if not hasattr(QtGui, "QUndoGroup"):
    QtGui.QUndoGroup = QUndoGroup
if not hasattr(QtGui, "QUndoStack"):
    QtGui.QUndoStack = QUndoStack
if not hasattr(QtCore, "Signal"):
    QtCore.Signal = Signal
if not hasattr(QtWidgets.QApplication, "exec"):
    QtWidgets.QApplication.exec = QtWidgets.QApplication.exec_
if not hasattr(QtWidgets.QDialog, "exec"):
    QtWidgets.QDialog.exec = QtWidgets.QDialog.exec_
if not hasattr(QtWidgets.QMenu, "exec"):
    QtWidgets.QMenu.exec = QtWidgets.QMenu.exec_


def is_macos() -> bool:
    """Return True when running on macOS."""
    return platform.system() == "Darwin"


def event_pos(event) -> QtCore.QPoint:
    """Return integer QPoint position for mouse/wheel events across Qt5 and Qt6."""
    if hasattr(event, "position"):
        return event.position().toPoint()
    return event.pos()


def line_intersects(
    line1: QtCore.QLineF, line2: QtCore.QLineF
) -> Tuple[QtCore.QLineF.IntersectType, QtCore.QPointF]:
    """Cross-version QLineF intersection returning (IntersectType, QPointF)."""
    if PYSIDE6 or PYQT6:
        return line1.intersects(line2)
    point = QtCore.QPointF()
    intersect_type = line1.intersects(line2, point)
    return intersect_type, point


def enable_high_dpi() -> None:
    """Enable High-DPI scaling on Qt5 bindings (Qt6 enables it automatically)."""
    if PYSIDE2 or PYQT5:
        try:
            QtWidgets.QApplication.setAttribute(
                QtCore.Qt.AA_EnableHighDpiScaling, True
            )
            QtWidgets.QApplication.setAttribute(
                QtCore.Qt.AA_UseHighDpiPixmaps, True
            )
        except Exception:
            pass
