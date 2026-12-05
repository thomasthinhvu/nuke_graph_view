# Copyright (C) 2026  thomasthinhvu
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

import glob
import os
import re
from typing import List, Optional, Tuple

from nkview.commands import BatchEditKnobCommand
from nkview.qt import QtCore, QtGui, QtWidgets
from nuke_parser.parser import Node

_ASSET_CLASSES = (
    "Read",
    "Write",
    "DeepRead",
    "DeepWrite",
    "ReadGeo2",
    "WriteGeo",
    "Camera3",
    "Camera4",
    "LiveGroup",
    "OCIOFileTransform",
    "Vectorfield",
)
_PATH_KNOBS = ("file", "proxy", "vfield_file")
_VERSION_RE = re.compile(r"([vV])(\d{2,5})")


def _checkAssetStatus(path_str: str) -> str:
    if not path_str:
        return "Empty"
    norm = path_str.replace("\\", "/")
    if os.path.exists(norm):
        return "Found"
    # Handle sequence patterns like ####, %04d, or <UDIM>.
    pattern = re.sub(r"#+|%\d*d|<UDIM>", "*", norm)
    if "*" in pattern:
        parent = os.path.dirname(pattern)
        if os.path.isdir(parent) and glob.glob(pattern):
            return "Found (Seq)"
    return "Missing"


class AssetManagerPanel(QtWidgets.QWidget):
    """Panel for inspecting media paths, checking missing files, and cross-OS path remapping."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__(parent)
        self._graph = None
        self._entries: List[Tuple[Node, str]] = []

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        header = QtWidgets.QLabel("Asset & Path Remapper")
        font = header.font()
        font.setBold(True)
        font.setPointSize(11)
        header.setFont(font)
        layout.addWidget(header)

        refresh_btn = QtWidgets.QPushButton("Refresh Assets")
        refresh_btn.clicked.connect(self.refresh)
        layout.addWidget(refresh_btn)

        self._table = QtWidgets.QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Status", "Node", "Knob", "Path"])
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._table.itemClicked.connect(self._onRowClicked)
        layout.addWidget(self._table, 1)

        # Batch Find & Replace
        remap_group = QtWidgets.QGroupBox("Cross-OS Path Remap (Win / macOS / Linux)")
        remap_form = QtWidgets.QFormLayout(remap_group)

        self._find_edit = QtWidgets.QLineEdit()
        self._find_edit.setPlaceholderText("e.g. Z:/shows/ or /mnt/shows/")
        self._replace_edit = QtWidgets.QLineEdit()
        self._replace_edit.setPlaceholderText("e.g. /Volumes/shows/")

        remap_form.addRow("Find:", self._find_edit)
        remap_form.addRow("Replace:", self._replace_edit)

        btn_row = QtWidgets.QHBoxLayout()
        remap_all_btn = QtWidgets.QPushButton("Remap All")
        remap_all_btn.clicked.connect(lambda: self.applyRemap(only_selected=False))
        remap_sel_btn = QtWidgets.QPushButton("Remap Selected")
        remap_sel_btn.clicked.connect(lambda: self.applyRemap(only_selected=True))
        btn_row.addWidget(remap_all_btn)
        btn_row.addWidget(remap_sel_btn)
        remap_form.addRow(btn_row)

        ver_row = QtWidgets.QHBoxLayout()
        vup_btn = QtWidgets.QPushButton("Version Up (+1)")
        vup_btn.clicked.connect(lambda: self.bumpVersion(1))
        vdown_btn = QtWidgets.QPushButton("Version Down (-1)")
        vdown_btn.clicked.connect(lambda: self.bumpVersion(-1))
        ver_row.addWidget(vup_btn)
        ver_row.addWidget(vdown_btn)
        remap_form.addRow("Version:", ver_row)

        layout.addWidget(remap_group)

    def bindGraph(self, graph_widget) -> None:
        self._graph = graph_widget
        self.refresh()

    def refresh(self) -> None:
        self._table.setRowCount(0)
        self._entries = []
        if self._graph is None or self._graph.rootNode() is None:
            return

        for node in self._graph.rootNode().allNodes(_ASSET_CLASSES):
            for k in _PATH_KNOBS:
                val = node.knob(k)
                if isinstance(val, str) and val:
                    self._entries.append((node, k))

        for row, (node, knob_name) in enumerate(self._entries):
            val = str(node.knob(knob_name) or "")
            status = _checkAssetStatus(val)
            self._table.insertRow(row)

            st_item = QtWidgets.QTableWidgetItem(status)
            st_item.setData(QtCore.Qt.UserRole, (node, knob_name))
            if status.startswith("Found"):
                st_item.setForeground(QtGui.QBrush(QtGui.QColor(74, 222, 128)))
            elif status == "Missing":
                st_item.setForeground(QtGui.QBrush(QtGui.QColor(248, 113, 113)))
            self._table.setItem(row, 0, st_item)
            self._table.setItem(row, 1, QtWidgets.QTableWidgetItem(node.name()))
            self._table.setItem(row, 2, QtWidgets.QTableWidgetItem(knob_name))
            self._table.setItem(row, 3, QtWidgets.QTableWidgetItem(val))

    def _onRowClicked(self, item: QtWidgets.QTableWidgetItem) -> None:
        if self._graph is None:
            return
        first = self._table.item(item.row(), 0)
        data = first.data(QtCore.Qt.UserRole) if first else None
        if data and isinstance(data[0], Node):
            self._graph.focusNode(data[0])

    def _targetEntries(self, only_selected: bool) -> List[Tuple[Node, str]]:
        if not only_selected:
            return list(self._entries)
        rows = {idx.row() for idx in self._table.selectedIndexes()}
        out: List[Tuple[Node, str]] = []
        for r in sorted(rows):
            item = self._table.item(r, 0)
            if item:
                data = item.data(QtCore.Qt.UserRole)
                if data:
                    out.append(data)
        return out

    def applyRemap(self, only_selected: bool = False) -> None:
        if self._graph is None:
            return
        find_txt = self._find_edit.text()
        repl_txt = self._replace_edit.text()
        if not find_txt:
            return
        edits = []
        for node, knob_name in self._targetEntries(only_selected):
            val = str(node.knob(knob_name) or "")
            if find_txt in val:
                edits.append((node, knob_name, val.replace(find_txt, repl_txt)))
        if edits:
            self._graph.undoStack().push(
                BatchEditKnobCommand(self._graph, edits, f"Remap {len(edits)} path(s)")
            )
            self.refresh()

    def bumpVersion(self, delta: int) -> None:
        if self._graph is None:
            return
        targets = self._targetEntries(only_selected=True) or list(self._entries)
        edits = []
        for node, knob_name in targets:
            val = str(node.knob(knob_name) or "")
            if not _VERSION_RE.search(val):
                continue

            def _repl(m: re.Match) -> str:
                prefix, num_str = m.group(1), m.group(2)
                new_num = max(0, int(num_str) + delta)
                return f"{prefix}{new_num:0{len(num_str)}d}"

            new_val = _VERSION_RE.sub(_repl, val)
            if new_val != val:
                edits.append((node, knob_name, new_val))
        if edits:
            self._graph.undoStack().push(
                BatchEditKnobCommand(self._graph, edits, f"Version {'Up' if delta > 0 else 'Down'}")
            )
            self.refresh()
