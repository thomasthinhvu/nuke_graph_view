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

import json
from typing import Any, List, Optional

from nkview.commands import (
    ConnectCommand,
    DisconnectCommand,
    EditKnobCommand,
    EditRawBlockCommand,
    RemoveKnobCommand,
    RenameNodeCommand,
    ToggleDisableCommand,
    formatRawBodyText,
)
from nkview.gui_nodes import defaultNodeColor, niceInputName, nukeColorToRgb, rgbToNukeColor
from nkview.qt import QtCore, QtGui, QtWidgets
from nuke_parser.parser import Node, wouldCreateCycle


def _parseTypedValue(text: str) -> Any:
    stripped = text.strip()
    if stripped.lower() == "true":
        return True
    if stripped.lower() == "false":
        return False
    try:
        return int(stripped)
    except ValueError:
        pass
    try:
        return float(stripped)
    except ValueError:
        pass
    if stripped.startswith("[") and stripped.endswith("]"):
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            pass
    return text


class PropertiesPanel(QtWidgets.QWidget):
    """Dockable inspector panel for editing node properties, inputs, knobs, and raw NK."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__(parent)
        self._graph = None
        self._node: Optional[Node] = None
        self._root: Optional[Node] = None
        self._updating = False

        self.setMinimumWidth(290)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self._header_label = QtWidgets.QLabel("No node selected (Root)")
        font = self._header_label.font()
        font.setBold(True)
        font.setPointSize(11)
        self._header_label.setFont(font)
        layout.addWidget(self._header_label)

        self._tabs = QtWidgets.QTabWidget(self)
        layout.addWidget(self._tabs)

        # --- Tab 1: Properties ---
        prop_scroll = QtWidgets.QScrollArea()
        prop_scroll.setWidgetResizable(True)
        prop_container = QtWidgets.QWidget()
        prop_layout = QtWidgets.QVBoxLayout(prop_container)
        prop_layout.setSpacing(8)

        # Basic info group
        self._basic_group = QtWidgets.QGroupBox("Node")
        basic_form = QtWidgets.QFormLayout(self._basic_group)

        self._class_value = QtWidgets.QLabel("-")
        self._name_edit = QtWidgets.QLineEdit()
        self._name_edit.editingFinished.connect(self._onNameChanged)

        self._disable_check = QtWidgets.QCheckBox("Disabled (bypass)")
        self._disable_check.toggled.connect(self._onDisableToggled)

        color_row = QtWidgets.QHBoxLayout()
        self._color_btn = QtWidgets.QPushButton("Pick Color")
        self._color_btn.clicked.connect(self._onPickColor)
        self._color_reset_btn = QtWidgets.QPushButton("Reset")
        self._color_reset_btn.clicked.connect(self._onResetColor)
        color_row.addWidget(self._color_btn)
        color_row.addWidget(self._color_reset_btn)

        pos_row = QtWidgets.QHBoxLayout()
        self._xpos_spin = QtWidgets.QSpinBox()
        self._xpos_spin.setRange(-1000000, 1000000)
        self._xpos_spin.valueChanged.connect(self._onPosChanged)
        self._ypos_spin = QtWidgets.QSpinBox()
        self._ypos_spin.setRange(-1000000, 1000000)
        self._ypos_spin.valueChanged.connect(self._onPosChanged)
        pos_row.addWidget(QtWidgets.QLabel("X:"))
        pos_row.addWidget(self._xpos_spin)
        pos_row.addWidget(QtWidgets.QLabel("Y:"))
        pos_row.addWidget(self._ypos_spin)

        self._label_edit = QtWidgets.QLineEdit()
        self._label_edit.editingFinished.connect(self._onLabelChanged)

        basic_form.addRow("Class:", self._class_value)
        basic_form.addRow("Name:", self._name_edit)
        basic_form.addRow("", self._disable_check)
        basic_form.addRow("Tile Color:", color_row)
        basic_form.addRow("Position:", pos_row)
        basic_form.addRow("Label:", self._label_edit)
        prop_layout.addWidget(self._basic_group)

        # Inputs group
        self._inputs_group = QtWidgets.QGroupBox("Input Connections")
        inputs_vlayout = QtWidgets.QVBoxLayout(self._inputs_group)
        self._inputs_form = QtWidgets.QFormLayout()
        inputs_vlayout.addLayout(self._inputs_form)

        add_slot_btn = QtWidgets.QPushButton("+ Add Input Slot")
        add_slot_btn.clicked.connect(self._onAddInputSlot)
        inputs_vlayout.addWidget(add_slot_btn)
        prop_layout.addWidget(self._inputs_group)

        # Knobs table group
        self._knobs_group = QtWidgets.QGroupBox("Knobs")
        knobs_vlayout = QtWidgets.QVBoxLayout(self._knobs_group)
        self._knobs_table = QtWidgets.QTableWidget(0, 2)
        self._knobs_table.setHorizontalHeaderLabels(["Knob", "Value"])
        self._knobs_table.horizontalHeader().setStretchLastSection(True)
        self._knobs_table.verticalHeader().setVisible(False)
        self._knobs_table.setMinimumHeight(200)
        self._knobs_table.itemChanged.connect(self._onKnobTableEdited)
        knobs_vlayout.addWidget(self._knobs_table)

        knob_btns = QtWidgets.QHBoxLayout()
        add_knob_btn = QtWidgets.QPushButton("+ Add Knob")
        add_knob_btn.clicked.connect(self._onAddKnob)
        del_knob_btn = QtWidgets.QPushButton("- Remove Knob")
        del_knob_btn.clicked.connect(self._onRemoveKnob)
        knob_btns.addWidget(add_knob_btn)
        knob_btns.addWidget(del_knob_btn)
        knobs_vlayout.addLayout(knob_btns)
        prop_layout.addWidget(self._knobs_group)

        prop_layout.addStretch()
        prop_scroll.setWidget(prop_container)
        self._tabs.addTab(prop_scroll, "Properties")

        # --- Tab 2: Raw NK ---
        raw_widget = QtWidgets.QWidget()
        raw_layout = QtWidgets.QVBoxLayout(raw_widget)
        self._raw_edit = QtWidgets.QPlainTextEdit()
        mono = QtGui.QFont("Consolas" if QtCore.QSysInfo.productType() == "windows" else "Monospace")
        mono.setStyleHint(QtGui.QFont.Monospace)
        mono.setPointSize(10)
        self._raw_edit.setFont(mono)
        raw_layout.addWidget(self._raw_edit)

        self._apply_raw_btn = QtWidgets.QPushButton("Apply Raw Block")
        self._apply_raw_btn.clicked.connect(self._onApplyRaw)
        raw_layout.addWidget(self._apply_raw_btn)
        self._tabs.addTab(raw_widget, "Raw NK")

        self.setNode(None, None)

    def bindGraph(self, graph_widget) -> None:
        self._graph = graph_widget

    def refresh(self) -> None:
        self.setNode(self._node, self._root)

    def setNode(self, nk_node: Optional[Node], root_node: Optional[Node]) -> None:
        self._updating = True
        self._node = nk_node
        self._root = root_node

        target = nk_node if nk_node is not None else root_node
        if target is None:
            self._header_label.setText("No script loaded")
            self._basic_group.setEnabled(False)
            self._inputs_group.setVisible(False)
            self._knobs_group.setEnabled(False)
            self._apply_raw_btn.setEnabled(False)
            self._raw_edit.setPlainText("")
            self._knobs_table.setRowCount(0)
            self._updating = False
            return

        is_root = nk_node is None
        self._basic_group.setEnabled(True)
        self._knobs_group.setEnabled(True)
        self._apply_raw_btn.setEnabled(not is_root)
        self._inputs_group.setVisible(not is_root)

        if is_root:
            total = len(root_node.allNodes()) if root_node else 0
            self._header_label.setText(f"Root Script ({total} nodes)")
        else:
            self._header_label.setText(f"{target.name()} [{target.Class()}]")

        self._class_value.setText(target.Class())
        self._name_edit.setText(target.name())
        self._name_edit.setEnabled(not is_root)
        self._disable_check.setChecked(target.disable())
        self._disable_check.setEnabled(not is_root)

        self._xpos_spin.setEnabled(not is_root)
        self._ypos_spin.setEnabled(not is_root)
        self._xpos_spin.setValue(int(target.xpos() or 0))
        self._ypos_spin.setValue(int(target.ypos() or 0))
        self._label_edit.setText(str(target.knob("label", "") or ""))

        hex_color = target.knob("tile_color")
        qcol = nukeColorToRgb(hex_color) if hex_color else defaultNodeColor(target.Class())
        self._color_btn.setStyleSheet(
            f"background-color: {qcol.name()}; color: {'white' if qcol.lightness() < 110 else 'black'};"
        )
        self._color_btn.setEnabled(not is_root)
        self._color_reset_btn.setEnabled(not is_root and bool(hex_color))

        # Populate inputs section.
        self._rebuildInputsSection(target if not is_root else None)

        # Populate knobs table.
        self._rebuildKnobsTable(target)

        # Populate Raw NK.
        self._raw_edit.setPlainText(formatRawBodyText(target))
        self._raw_edit.setReadOnly(is_root)

        self._updating = False

    def _rebuildInputsSection(self, node: Optional[Node]) -> None:
        while self._inputs_form.rowCount() > 0:
            self._inputs_form.removeRow(0)
        if node is None or node.parent() is None:
            return

        siblings = [
            s
            for s in node.parent().children()
            if s is not node and not wouldCreateCycle(s, node)
        ]

        slots = node.inputSlots()
        for idx, connected in enumerate(slots):
            row_widget = QtWidgets.QWidget()
            row_layout = QtWidgets.QHBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(4)

            combo = QtWidgets.QComboBox()
            combo.addItem("<None>", None)
            selected_idx = 0
            for s_idx, sib in enumerate(siblings, start=1):
                combo.addItem(f"{sib.name()} ({sib.Class()})", sib)
                if sib is connected:
                    selected_idx = s_idx
            combo.setCurrentIndex(selected_idx)
            combo.currentIndexChanged.connect(
                lambda _i, slot=idx, cb=combo: self._onInputComboChanged(slot, cb)
            )

            disc_btn = QtWidgets.QPushButton("x")
            disc_btn.setFixedWidth(24)
            disc_btn.setToolTip("Disconnect this input")
            disc_btn.clicked.connect(
                lambda _c=False, slot=idx: self._onDisconnectSlot(slot)
            )

            row_layout.addWidget(combo, 1)
            row_layout.addWidget(disc_btn)
            label = f"In {idx} ({niceInputName(idx, node.Class(), len(slots))})"
            self._inputs_form.addRow(label, row_widget)

    def _rebuildKnobsTable(self, node: Node) -> None:
        self._knobs_table.blockSignals(True)
        self._knobs_table.setRowCount(0)
        skip = {"inputs", "name", "xpos", "ypos", "disable"}
        knobs = {k: v for k, v in node.editableKnobs().items() if k not in skip}
        for row, (key, val) in enumerate(sorted(knobs.items())):
            self._knobs_table.insertRow(row)
            key_item = QtWidgets.QTableWidgetItem(str(key))
            key_item.setFlags(key_item.flags() & ~QtCore.Qt.ItemIsEditable)
            val_item = QtWidgets.QTableWidgetItem(
                json.dumps(val) if isinstance(val, list) else str(val)
            )
            self._knobs_table.setItem(row, 0, key_item)
            self._knobs_table.setItem(row, 1, val_item)
        self._knobs_table.blockSignals(False)

    def _pushCommand(self, cmd) -> None:
        if self._graph is not None:
            self._graph.undoStack().push(cmd)

    def _onNameChanged(self) -> None:
        if self._updating or self._node is None or self._graph is None:
            return
        new_name = self._name_edit.text().strip()
        if not new_name or new_name == self._node.name():
            return
        parent = self._node.parent()
        if parent and any(c is not self._node and c.name() == new_name for c in parent.children()):
            QtWidgets.QMessageBox.warning(
                self, "Duplicate Name", f"A sibling node named '{new_name}' already exists."
            )
            self._updating = True
            self._name_edit.setText(self._node.name())
            self._updating = False
            return
        self._pushCommand(RenameNodeCommand(self._graph, self._node, new_name))

    def _onDisableToggled(self, checked: bool) -> None:
        if self._updating or self._node is None or self._graph is None:
            return
        if self._node.disable() != checked:
            self._pushCommand(ToggleDisableCommand(self._graph, [self._node]))

    def _onPickColor(self) -> None:
        if self._node is None or self._graph is None:
            return
        hex_color = self._node.knob("tile_color")
        initial = nukeColorToRgb(hex_color) if hex_color else defaultNodeColor(self._node.Class())
        chosen = QtWidgets.QColorDialog.getColor(initial, self, "Select Tile Color")
        if chosen.isValid():
            self._pushCommand(
                EditKnobCommand(self._graph, self._node, "tile_color", rgbToNukeColor(chosen))
            )

    def _onResetColor(self) -> None:
        if self._node is None or self._graph is None:
            return
        if self._node.hasKnob("tile_color"):
            self._pushCommand(RemoveKnobCommand(self._graph, self._node, "tile_color"))

    def _onPosChanged(self) -> None:
        if self._updating or self._node is None or self._graph is None:
            return
        nx, ny = self._xpos_spin.value(), self._ypos_spin.value()
        ox, oy = int(self._node.xpos() or 0), int(self._node.ypos() or 0)
        if (nx, ny) != (ox, oy):
            from nkview.commands import MoveNodesCommand

            self._pushCommand(MoveNodesCommand(self._graph, [(self._node, (ox, oy), (nx, ny))]))

    def _onLabelChanged(self) -> None:
        if self._updating or self._graph is None:
            return
        target = self._node if self._node is not None else self._root
        if target is None:
            return
        new_val = self._label_edit.text()
        if str(target.knob("label", "") or "") != new_val:
            self._pushCommand(EditKnobCommand(self._graph, target, "label", new_val))

    def _onInputComboChanged(self, slot: int, combo: QtWidgets.QComboBox) -> None:
        if self._updating or self._node is None or self._graph is None:
            return
        src = combo.currentData()
        if src is self._node.input(slot):
            return
        if src is None:
            self._pushCommand(DisconnectCommand(self._graph, self._node, slot))
        else:
            self._pushCommand(ConnectCommand(self._graph, src, self._node, slot))

    def _onDisconnectSlot(self, slot: int) -> None:
        if self._node is None or self._graph is None:
            return
        if self._node.input(slot) is not None:
            self._pushCommand(DisconnectCommand(self._graph, self._node, slot))

    def _onAddInputSlot(self) -> None:
        if self._node is None or self._graph is None:
            return
        new_count = self._node.inputCount() + 1
        self._pushCommand(EditKnobCommand(self._graph, self._node, "inputs", new_count))
        self._graph.onWiringChanged(self._node.parent())

    def _onKnobTableEdited(self, item: QtWidgets.QTableWidgetItem) -> None:
        if self._updating or self._graph is None or item.column() != 1:
            return
        target = self._node if self._node is not None else self._root
        if target is None:
            return
        key_item = self._knobs_table.item(item.row(), 0)
        if not key_item:
            return
        key = key_item.text()
        parsed = _parseTypedValue(item.text())
        self._pushCommand(EditKnobCommand(self._graph, target, key, parsed))

    def _onAddKnob(self) -> None:
        if self._graph is None:
            return
        target = self._node if self._node is not None else self._root
        if target is None:
            return
        key, ok1 = QtWidgets.QInputDialog.getText(self, "Add Knob", "Knob name:")
        if not ok1 or not key.strip():
            return
        val_str, ok2 = QtWidgets.QInputDialog.getText(self, "Add Knob", f"Value for '{key.strip()}':")
        if not ok2:
            return
        self._pushCommand(
            EditKnobCommand(self._graph, target, key.strip(), _parseTypedValue(val_str))
        )

    def _onRemoveKnob(self) -> None:
        if self._graph is None:
            return
        target = self._node if self._node is not None else self._root
        if target is None:
            return
        row = self._knobs_table.currentRow()
        if row < 0:
            return
        key_item = self._knobs_table.item(row, 0)
        if key_item:
            self._pushCommand(RemoveKnobCommand(self._graph, target, key_item.text()))

    def _onApplyRaw(self) -> None:
        if self._node is None or self._graph is None:
            return
        self._pushCommand(
            EditRawBlockCommand(self._graph, self._node, self._raw_edit.toPlainText())
        )
