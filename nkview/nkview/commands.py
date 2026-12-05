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

import copy
from typing import Any, Dict, List, Optional, Tuple

from nkview.qt import QtGui
from nuke_parser.parser import (
    Node,
    createNode,
    parseNkString,
    uniqueNodeName,
    wouldCreateCycle,
)
from nuke_parser.serializer import _serializeNodeBody


class MoveNodesCommand(QtGui.QUndoCommand):
    """Move one or more nodes to new (xpos, ypos) coordinates."""

    def __init__(
        self,
        graph_widget,
        moves: List[Tuple[Node, Tuple[int, int], Tuple[int, int]]],
    ):
        label = f"Move {moves[0][0].name()}" if len(moves) == 1 else f"Move {len(moves)} nodes"
        super().__init__(label)
        self._graph = graph_widget
        self._moves = moves

    def redo(self) -> None:
        for node, _, new_pos in self._moves:
            node.setXpos(new_pos[0])
            node.setYpos(new_pos[1])
            self._graph.refreshNodeVisual(node)
        self._graph.notifyGraphModified(rebuild_outliner=False)

    def undo(self) -> None:
        for node, old_pos, _ in self._moves:
            node.setXpos(old_pos[0])
            node.setYpos(old_pos[1])
            self._graph.refreshNodeVisual(node)
        self._graph.notifyGraphModified(rebuild_outliner=False)


class ResizeBackdropCommand(QtGui.QUndoCommand):
    """Resize a BackdropNode's bdwidth and bdheight."""

    def __init__(
        self,
        graph_widget,
        node: Node,
        old_size: Tuple[int, int],
        new_size: Tuple[int, int],
    ):
        super().__init__(f"Resize {node.name()}")
        self._graph = graph_widget
        self._node = node
        self._old_size = old_size
        self._new_size = new_size

    def redo(self) -> None:
        self._node.setKnob("bdwidth", self._new_size[0])
        self._node.setKnob("bdheight", self._new_size[1])
        self._graph.refreshNodeVisual(self._node)
        self._graph.notifyGraphModified(rebuild_outliner=False)

    def undo(self) -> None:
        self._node.setKnob("bdwidth", self._old_size[0])
        self._node.setKnob("bdheight", self._old_size[1])
        self._graph.refreshNodeVisual(self._node)
        self._graph.notifyGraphModified(rebuild_outliner=False)


class AddNodeCommand(QtGui.QUndoCommand):
    """Add a new node to a container, optionally auto-connecting to an upstream node."""

    def __init__(
        self,
        graph_widget,
        parent_node: Node,
        nk_node: Node,
        connect_from: Optional[Node] = None,
        connect_slot: int = 0,
    ):
        super().__init__(f"Add {nk_node.name()}")
        self._graph = graph_widget
        self._parent = parent_node
        self._node = nk_node
        self._connect_from = connect_from
        self._connect_slot = connect_slot

    def redo(self) -> None:
        self._parent.addChild(self._node)
        if self._connect_from is not None and not wouldCreateCycle(
            self._connect_from, self._node
        ):
            self._node.setInput(self._connect_slot, self._connect_from)
        self._graph.onNodeAdded(self._parent, self._node)

    def undo(self) -> None:
        self._node.disconnectAll()
        self._parent.removeChild(self._node)
        self._graph.onNodeRemoved(self._parent, self._node)


class DeleteNodesCommand(QtGui.QUndoCommand):
    """Delete nodes with optional Nuke-style pipe bridging."""

    def __init__(
        self,
        graph_widget,
        parent_node: Node,
        nodes: List[Node],
        bridge: bool = True,
    ):
        label = (
            f"Delete {nodes[0].name()}"
            if len(nodes) == 1
            else f"Delete {len(nodes)} nodes"
        )
        super().__init__(label)
        self._graph = graph_widget
        self._parent = parent_node
        self._nodes = [n for n in nodes if n in parent_node.children()]
        self._bridge = bridge

        # Snapshot state for exact Undo restoration.
        self._child_indices: Dict[Node, int] = {
            n: list(parent_node.children()).index(n) for n in self._nodes
        }
        self._saved_inputs: Dict[Node, List[Optional[Node]]] = {
            n: list(n.inputSlots()) for n in self._nodes
        }
        self._saved_downstream: List[Tuple[Node, int, Node]] = []
        node_set = set(self._nodes)
        for sibling in parent_node.children():
            if sibling in node_set:
                continue
            for idx, inp in enumerate(sibling.inputSlots()):
                if inp in node_set:
                    self._saved_downstream.append((sibling, idx, inp))

    def _resolveBridgeInput(self, node: Node, deleting: set) -> Optional[Node]:
        cur: Optional[Node] = node
        visited = set()
        while cur is not None and cur in deleting:
            if cur in visited:
                return None
            visited.add(cur)
            cur = cur.input(0)
        return cur

    def redo(self) -> None:
        deleting = set(self._nodes)
        bridge_targets: List[Tuple[Node, int, Optional[Node]]] = []
        if self._bridge:
            for downstream, idx, deleted_inp in self._saved_downstream:
                replacement = self._resolveBridgeInput(deleted_inp, deleting)
                bridge_targets.append((downstream, idx, replacement))

        for node in self._nodes:
            node.disconnectAll()
            self._parent.removeChild(node)

        for downstream, idx, replacement in bridge_targets:
            if replacement is not None and not wouldCreateCycle(replacement, downstream):
                downstream.setInput(idx, replacement)
            else:
                downstream.setInput(idx, None, allow_grow=False)

        self._graph.onNodesBulkChanged(self._parent)

    def undo(self) -> None:
        for node in sorted(self._nodes, key=lambda n: self._child_indices[n]):
            self._parent.addChild(node, index=self._child_indices[node])

        for node in self._nodes:
            for idx, inp in enumerate(self._saved_inputs[node]):
                node.setInput(idx, inp)

        for downstream, idx, old_inp in self._saved_downstream:
            downstream.setInput(idx, old_inp)

        self._graph.onNodesBulkChanged(self._parent)


class ConnectCommand(QtGui.QUndoCommand):
    """Connect `source_node` into `target_node` at `input_index`."""

    def __init__(
        self,
        graph_widget,
        source_node: Node,
        target_node: Node,
        input_index: int,
    ):
        super().__init__(f"Connect {source_node.name()} -> {target_node.name()}[{input_index}]")
        self._graph = graph_widget
        self._source = source_node
        self._target = target_node
        self._index = input_index
        self._old_input = target_node.input(input_index)
        self._old_count = target_node.inputCount()

    def redo(self) -> None:
        self._target.setInput(self._index, self._source, allow_grow=True)
        self._graph.onWiringChanged(self._target.parent())

    def undo(self) -> None:
        self._target.setInput(self._index, self._old_input, allow_grow=True)
        while self._target.inputCount() > self._old_count:
            self._target._inputs.pop()
            self._target._syncInputsKnob()
        self._graph.onWiringChanged(self._target.parent())


class DisconnectCommand(QtGui.QUndoCommand):
    """Disconnect a specific input slot on `target_node`."""

    def __init__(self, graph_widget, target_node: Node, input_index: int):
        super().__init__(f"Disconnect {target_node.name()}[{input_index}]")
        self._graph = graph_widget
        self._target = target_node
        self._index = input_index
        self._old_input = target_node.input(input_index)

    def redo(self) -> None:
        self._target.disconnectInput(self._index)
        self._graph.onWiringChanged(self._target.parent())

    def undo(self) -> None:
        self._target.setInput(self._index, self._old_input, allow_grow=True)
        self._graph.onWiringChanged(self._target.parent())


class InsertDotOnWireCommand(QtGui.QUndoCommand):
    """Insert a Dot node in the middle of an existing wire."""

    def __init__(
        self,
        graph_widget,
        parent_node: Node,
        source_node: Node,
        target_node: Node,
        input_index: int,
        xpos: int,
        ypos: int,
    ):
        super().__init__("Insert Dot")
        self._graph = graph_widget
        self._parent = parent_node
        self._source = source_node
        self._target = target_node
        self._index = input_index
        self._dot = createNode("Dot", parent=None, xpos=xpos, ypos=ypos)
        self._dot._knobs["name"] = uniqueNodeName(parent_node, "Dot")

    def redo(self) -> None:
        self._parent.addChild(self._dot)
        self._dot.setInput(0, self._source)
        self._target.setInput(self._index, self._dot)
        self._graph.onNodesBulkChanged(self._parent)

    def undo(self) -> None:
        self._target.setInput(self._index, self._source)
        self._dot.disconnectAll()
        self._parent.removeChild(self._dot)
        self._graph.onNodesBulkChanged(self._parent)


class ToggleDisableCommand(QtGui.QUndoCommand):
    """Toggle `disable` knob on selected nodes."""

    def __init__(self, graph_widget, nodes: List[Node]):
        super().__init__("Toggle Disable")
        self._graph = graph_widget
        self._nodes = nodes
        self._old_states = {n: n.disable() for n in nodes}
        any_enabled = any(not s for s in self._old_states.values())
        self._new_state = any_enabled

    def redo(self) -> None:
        for node in self._nodes:
            node.setDisable(self._new_state)
            self._graph.refreshNodeVisual(node)
        self._graph.notifyGraphModified(rebuild_outliner=True)

    def undo(self) -> None:
        for node in self._nodes:
            node.setDisable(self._old_states[node])
            self._graph.refreshNodeVisual(node)
        self._graph.notifyGraphModified(rebuild_outliner=True)


class EditKnobCommand(QtGui.QUndoCommand):
    """Set or add a knob value on a node."""

    def __init__(self, graph_widget, node: Node, key: str, new_value: Any):
        super().__init__(f"Edit {node.name()}.{key}")
        self._graph = graph_widget
        self._node = node
        self._key = key
        self._had_key = node.hasKnob(key)
        self._old_value = copy.deepcopy(node.knob(key))
        self._new_value = copy.deepcopy(new_value)

    def redo(self) -> None:
        self._node.setKnob(self._key, copy.deepcopy(self._new_value))
        self._graph.refreshNodeVisual(self._node)
        self._graph.notifyGraphModified(rebuild_outliner=False)

    def undo(self) -> None:
        if self._had_key:
            self._node.setKnob(self._key, copy.deepcopy(self._old_value))
        else:
            self._node.removeKnob(self._key)
        self._graph.refreshNodeVisual(self._node)
        self._graph.notifyGraphModified(rebuild_outliner=False)


class RemoveKnobCommand(QtGui.QUndoCommand):
    """Delete a knob from a node."""

    def __init__(self, graph_widget, node: Node, key: str):
        super().__init__(f"Remove {node.name()}.{key}")
        self._graph = graph_widget
        self._node = node
        self._key = key
        self._old_value = copy.deepcopy(node.knob(key))

    def redo(self) -> None:
        self._node.removeKnob(self._key)
        self._graph.refreshNodeVisual(self._node)
        self._graph.notifyGraphModified(rebuild_outliner=False)

    def undo(self) -> None:
        self._node.setKnob(self._key, copy.deepcopy(self._old_value))
        self._graph.refreshNodeVisual(self._node)
        self._graph.notifyGraphModified(rebuild_outliner=False)


class RenameNodeCommand(QtGui.QUndoCommand):
    """Rename a node and keep scene maps & outliner synchronized."""

    def __init__(self, graph_widget, node: Node, new_name: str):
        super().__init__(f"Rename {node.name()} -> {new_name}")
        self._graph = graph_widget
        self._node = node
        self._old_name = node.name()
        self._new_name = new_name

    def redo(self) -> None:
        self._node.setName(self._new_name)
        self._graph.onNodeRenamed(self._node)

    def undo(self) -> None:
        self._node.setName(self._old_name)
        self._graph.onNodeRenamed(self._node)


class EditRawBlockCommand(QtGui.QUndoCommand):
    """Replace a node's knobs from an edited raw .nk block."""

    def __init__(self, graph_widget, node: Node, raw_body_text: str):
        super().__init__(f"Edit Raw NK ({node.name()})")
        self._graph = graph_widget
        self._node = node
        self._old_knobs = copy.deepcopy(node._knobs)
        self._old_raw = copy.deepcopy(node._raw_knobs)
        self._new_body_text = raw_body_text

    def redo(self) -> None:
        snippet = f"{self._node.Class()} {{\n{self._new_body_text}\n}}\n"
        parsed = parseNkString(snippet)
        if parsed.children():
            new_node = parsed.children()[0]
            self._node._knobs = copy.deepcopy(new_node._knobs)
            self._node._raw_knobs = copy.deepcopy(new_node._raw_knobs)
            self._graph.refreshNodeVisual(self._node)
            self._graph.notifyGraphModified(rebuild_outliner=True)

    def undo(self) -> None:
        self._node._knobs = copy.deepcopy(self._old_knobs)
        self._node._raw_knobs = copy.deepcopy(self._old_raw)
        self._graph.refreshNodeVisual(self._node)
        self._graph.notifyGraphModified(rebuild_outliner=True)


class PasteNodesCommand(QtGui.QUndoCommand):
    """Paste/duplicate a subgraph of nodes preserving internal wiring."""

    def __init__(
        self,
        graph_widget,
        parent_node: Node,
        template_nodes: List[Node],
        offset: Tuple[int, int] = (40, 40),
    ):
        super().__init__(f"Paste {len(template_nodes)} node(s)")
        self._graph = graph_widget
        self._parent = parent_node
        self._created: List[Node] = []

        # Build clones of templates with unique names & offset positions.
        remap: Dict[Node, Node] = {}
        existing_names = {c.name() for c in parent_node.children()}

        for tpl in template_nodes:
            knobs = copy.deepcopy(tpl._knobs)
            base_name = tpl.name() or tpl.Class()
            candidate = base_name
            idx = 1
            while candidate in existing_names:
                candidate = f"{base_name}_copy{idx}" if idx > 1 else f"{base_name}_copy"
                idx += 1
            existing_names.add(candidate)
            knobs["name"] = candidate
            knobs["xpos"] = int((tpl.xpos() or 0) + offset[0])
            knobs["ypos"] = int((tpl.ypos() or 0) + offset[1])

            new_node = Node(tpl.Class(), knobs)
            new_node._optional_inputs = tpl._optional_inputs
            remap[tpl] = new_node
            self._created.append(new_node)

        # Preserve internal wires among the pasted subset.
        for tpl in template_nodes:
            new_node = remap[tpl]
            for slot_idx, inp in enumerate(tpl.inputSlots()):
                if inp in remap:
                    new_node.setInput(slot_idx, remap[inp])

    def createdNodes(self) -> List[Node]:
        return list(self._created)

    def redo(self) -> None:
        for node in self._created:
            self._parent.addChild(node)
        self._graph.onNodesBulkChanged(self._parent)
        self._graph.selectNodeObjects(self._created)

    def undo(self) -> None:
        for node in self._created:
            node.disconnectAll()
            self._parent.removeChild(node)
        self._graph.onNodesBulkChanged(self._parent)


def formatRawBodyText(node: Node) -> str:
    """Return the serialized body lines inside `{ ... }` for Raw NK inspection."""
    return "\n".join(_serializeNodeBody(node, " "))


class SwapInputsCommand(QtGui.QUndoCommand):
    """Swap input 0 and input 1 (e.g., Merge2 A/B swap) on selected nodes."""

    def __init__(self, graph_widget, nodes: List[Node]):
        super().__init__("Swap Inputs (Shift+X)")
        self._graph = graph_widget
        self._nodes = [n for n in nodes if n.inputCount() >= 2]

    def _swap(self) -> None:
        for node in self._nodes:
            in0 = node.input(0)
            in1 = node.input(1)
            node.setInput(0, in1, allow_grow=False)
            node.setInput(1, in0, allow_grow=False)
        if self._nodes:
            self._graph.onWiringChanged(self._nodes[0].parent())

    def redo(self) -> None:
        self._swap()

    def undo(self) -> None:
        self._swap()


class SpliceNodeOnWireCommand(QtGui.QUndoCommand):
    """Splice an unconnected single-input node onto an existing wire."""

    def __init__(
        self,
        graph_widget,
        node: Node,
        source_node: Node,
        target_node: Node,
        input_index: int,
    ):
        super().__init__(f"Splice {node.name()} onto wire")
        self._graph = graph_widget
        self._node = node
        self._source = source_node
        self._target = target_node
        self._index = input_index

    def redo(self) -> None:
        self._node.setInput(0, self._source)
        self._target.setInput(self._index, self._node)
        self._graph.onWiringChanged(self._target.parent())

    def undo(self) -> None:
        self._target.setInput(self._index, self._source)
        self._node.disconnectInput(0)
        self._graph.onWiringChanged(self._target.parent())


class BatchEditKnobCommand(QtGui.QUndoCommand):
    """Batch-edit knob values across multiple nodes (e.g., Path Remap / Version Up)."""

    def __init__(
        self,
        graph_widget,
        edits: List[Tuple[Node, str, Any]],
        description: str = "Batch Edit Knobs",
    ):
        super().__init__(description)
        self._graph = graph_widget
        self._edits = [
            (n, k, n.hasKnob(k), copy.deepcopy(n.knob(k)), copy.deepcopy(new_v))
            for n, k, new_v in edits
        ]

    def redo(self) -> None:
        for node, key, _, _, new_val in self._edits:
            node.setKnob(key, copy.deepcopy(new_val))
            self._graph.refreshNodeVisual(node)
        self._graph.notifyGraphModified(rebuild_outliner=False)

    def undo(self) -> None:
        for node, key, had_key, old_val, _ in self._edits:
            if had_key:
                node.setKnob(key, copy.deepcopy(old_val))
            else:
                node.removeKnob(key)
            self._graph.refreshNodeVisual(node)
        self._graph.notifyGraphModified(rebuild_outliner=False)

