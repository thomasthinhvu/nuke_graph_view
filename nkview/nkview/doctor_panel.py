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

import os
from typing import List, Optional

from nkview.commands import BatchEditKnobCommand, MoveNodesCommand, ToggleDisableCommand
from nkview.qt import QtCore, QtGui, QtWidgets
from nuke_parser.doctor import SuspectFinding, diffScripts, scanScript
from nuke_parser.parser import Node, parseNk
from nuke_parser.serializer import saveNk


class ScriptDoctorPanel(QtWidgets.QWidget):
    """Panel for scanning crash-suspect nodes, 1-click safe fixes, and visual .nk diff."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__(parent)
        self._graph = None
        self._findings: List[SuspectFinding] = []
        self._current_file: Optional[str] = None

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        header = QtWidgets.QLabel("Script Doctor & Visual Diff")
        font = header.font()
        font.setBold(True)
        font.setPointSize(11)
        header.setFont(font)
        layout.addWidget(header)

        # --- Crash Suspect Scanner ---
        top_btns = QtWidgets.QHBoxLayout()
        scan_btn = QtWidgets.QPushButton("Scan Script")
        scan_btn.clicked.connect(self.scanCurrent)
        disable_high_btn = QtWidgets.QPushButton("Disable High-Risk")
        disable_high_btn.clicked.connect(self.disableHighRisk)
        top_btns.addWidget(scan_btn)
        top_btns.addWidget(disable_high_btn)
        layout.addLayout(top_btns)

        fix_btns = QtWidgets.QHBoxLayout()
        dis_view_btn = QtWidgets.QPushButton("Disable Viewers/Writes")
        dis_view_btn.clicked.connect(self.disableViewersAndWrites)
        fix_coord_btn = QtWidgets.QPushButton("Fix Coords")
        fix_coord_btn.clicked.connect(self.fixExtremeCoords)
        safe_save_btn = QtWidgets.QPushButton("Save _SAFE.nk")
        safe_save_btn.clicked.connect(self.saveSafeCopy)
        fix_btns.addWidget(dis_view_btn)
        fix_btns.addWidget(fix_coord_btn)
        fix_btns.addWidget(safe_save_btn)
        layout.addLayout(fix_btns)

        self._summary_label = QtWidgets.QLabel("Click 'Scan Script' to inspect nodes.")
        layout.addWidget(self._summary_label)

        self._table = QtWidgets.QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Severity", "Node", "Class", "Reason"])
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._table.itemClicked.connect(self._onRowClicked)
        layout.addWidget(self._table, 2)

        dis_sel_btn = QtWidgets.QPushButton("Toggle Disable Selected Suspect(s)")
        dis_sel_btn.clicked.connect(self.toggleSelectedSuspects)
        layout.addWidget(dis_sel_btn)

        # --- Visual Diff ---
        diff_group = QtWidgets.QGroupBox("Visual .nk Diff")
        diff_layout = QtWidgets.QVBoxLayout(diff_group)

        diff_btns = QtWidgets.QHBoxLayout()
        cmp_btn = QtWidgets.QPushButton("Compare With .nk...")
        cmp_btn.clicked.connect(self.compareWithFile)
        clr_btn = QtWidgets.QPushButton("Clear Diff")
        clr_btn.clicked.connect(self.clearDiff)
        diff_btns.addWidget(cmp_btn)
        diff_btns.addWidget(clr_btn)
        diff_layout.addLayout(diff_btns)

        self._diff_label = QtWidgets.QLabel("No diff active.")
        diff_layout.addWidget(self._diff_label)

        self._diff_list = QtWidgets.QListWidget()
        self._diff_list.setMaximumHeight(130)
        diff_layout.addWidget(self._diff_list)
        layout.addWidget(diff_group, 1)

    def bindGraph(self, graph_widget, current_file: Optional[str] = None) -> None:
        self._graph = graph_widget
        self._current_file = current_file
        self.scanCurrent()

    def scanCurrent(self) -> None:
        self._table.setRowCount(0)
        self._findings = []
        if self._graph is None or self._graph.rootNode() is None:
            self._summary_label.setText("No script loaded.")
            return

        self._findings = scanScript(self._graph.rootNode())
        if not self._findings:
            self._summary_label.setText("Clean: 0 crash suspects found.")
            return

        high_count = sum(1 for f in self._findings if f.severity == "high")
        self._summary_label.setText(
            f"Found {len(self._findings)} suspect(s) ({high_count} high-risk)."
        )
        for row, f in enumerate(self._findings):
            self._table.insertRow(row)
            sev_item = QtWidgets.QTableWidgetItem(f.severity.upper())
            sev_item.setData(QtCore.Qt.UserRole, f.node)
            if f.severity == "high":
                sev_item.setForeground(QtGui.QBrush(QtGui.QColor(248, 113, 113)))
            else:
                sev_item.setForeground(QtGui.QBrush(QtGui.QColor(251, 191, 36)))
            self._table.setItem(row, 0, sev_item)
            self._table.setItem(row, 1, QtWidgets.QTableWidgetItem(f.node.name()))
            self._table.setItem(row, 2, QtWidgets.QTableWidgetItem(f.node.Class()))
            self._table.setItem(row, 3, QtWidgets.QTableWidgetItem(f.reason))

    def _onRowClicked(self, item: QtWidgets.QTableWidgetItem) -> None:
        if self._graph is None:
            return
        first = self._table.item(item.row(), 0)
        node = first.data(QtCore.Qt.UserRole) if first else None
        if isinstance(node, Node):
            self._graph.focusNode(node)

    def toggleSelectedSuspects(self) -> None:
        if self._graph is None:
            return
        rows = {idx.row() for idx in self._table.selectedIndexes()}
        nodes = [
            self._table.item(r, 0).data(QtCore.Qt.UserRole)
            for r in sorted(rows)
            if self._table.item(r, 0)
        ]
        nodes = [n for n in nodes if isinstance(n, Node)]
        if nodes:
            self._graph.undoStack().push(ToggleDisableCommand(self._graph, nodes))

    def disableHighRisk(self) -> None:
        if self._graph is None:
            return
        nodes = [
            f.node
            for f in self._findings
            if f.severity == "high" and not f.node.disable()
        ]
        if nodes:
            edits = [(n, "disable", True) for n in nodes]
            self._graph.undoStack().push(
                BatchEditKnobCommand(self._graph, edits, "Disable High-Risk Suspects")
            )
            self._summary_label.setText(f"Disabled {len(nodes)} high-risk node(s).")

    def disableViewersAndWrites(self) -> None:
        if self._graph is None or self._graph.rootNode() is None:
            return
        targets = [
            n
            for n in self._graph.rootNode().allNodes(("Viewer", "Write", "DeepWrite"))
            if not n.disable()
        ]
        if targets:
            edits = [(n, "disable", True) for n in targets]
            self._graph.undoStack().push(
                BatchEditKnobCommand(self._graph, edits, "Disable Viewers & Writes")
            )

    def fixExtremeCoords(self) -> None:
        if self._graph is None:
            return
        moves = []
        for idx, f in enumerate(self._findings):
            if f.category == "broken_coords":
                old = (f.node.xpos() or 0, f.node.ypos() or 0)
                new = (idx * 120, 0)
                moves.append((f.node, old, new))
        if moves:
            self._graph.undoStack().push(MoveNodesCommand(self._graph, moves))
            self.scanCurrent()

    def saveSafeCopy(self) -> None:
        if self._graph is None or self._graph.rootNode() is None:
            return
        base = self._current_file or os.path.join(QtCore.QDir.currentPath(), "script.nk")
        stem, ext = os.path.splitext(base)
        default_safe = f"{stem}_SAFE{ext or '.nk'}"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save Safe Copy", default_safe, "Nuke Script (*.nk)"
        )
        if path:
            saveNk(self._graph.rootNode(), path, create_backup=False)
            self._summary_label.setText(f"Saved safe copy: {os.path.basename(path)}")

    def compareWithFile(self) -> None:
        if self._graph is None or self._graph.rootNode() is None:
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Select Baseline .nk File to Compare...",
            os.path.dirname(self._current_file) if self._current_file else "",
            "Nuke Script (*.nk *.gizmo)",
        )
        if not path:
            return
        base_root = parseNk(path)
        diff = diffScripts(base_root, self._graph.rootNode())
        self._graph.setDiffHighlight(diff.added, set(diff.modified.keys()))

        self._diff_list.clear()
        self._diff_label.setText(
            f"+{len(diff.added)} added (green), "
            f"~{len(diff.modified)} modified (yellow), "
            f"-{len(diff.removed)} removed"
        )
        for p in sorted(diff.added):
            self._diff_list.addItem(f"[+] {p}")
        for p, msgs in sorted(diff.modified.items()):
            self._diff_list.addItem(f"[~] {p} ({'; '.join(msgs)})")
        for n in diff.removed:
            self._diff_list.addItem(f"[-] {n.path()} ({n.Class()})")

    def clearDiff(self) -> None:
        if self._graph is not None:
            self._graph.setDiffHighlight(set(), set())
        self._diff_list.clear()
        self._diff_label.setText("No diff active.")
