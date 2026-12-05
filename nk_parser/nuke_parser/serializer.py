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

import os
import shutil
import tempfile
from typing import Dict, List, Optional, Set

from nuke_parser.parser import Node, ROOT_NODE_CLASSES, RawKnobEntry

_GROUP_CLASSES = ("Group", "Gizmo", "VariableGroup")


def formatKnobValue(key: str, value: object) -> str:
    """Format a Python knob value into valid Nuke .nk Tcl syntax."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        inner = " ".join(formatKnobValue(key, v) for v in value)
        return "{" + inner + "}"

    text = str(value)
    if not text:
        return '""'

    # Preserve already-braced expressions or color arrays.
    if text.startswith("{") and text.endswith("}"):
        return text

    # Numeric or bare identifier without whitespace/special chars.
    if key == "tile_color" and text.startswith("0x"):
        return text

    needs_quotes = (
        any(ch.isspace() for ch in text)
        or any(ch in text for ch in ('"', "{", "}", "[", "]", "$", ";", "#"))
    )
    if needs_quotes:
        escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return text


def _emitKnobLine(indent: str, key: str, value: object) -> str:
    return f"{indent}{key} {formatKnobValue(key, value)}"


def _serializeNodeBody(node: Node, indent: str) -> List[str]:
    """Serialize all knobs inside a node's `{ ... }` block, preserving untouched raw lines."""
    lines: List[str] = []

    # 1. Inputs header.
    total_inputs = node.inputCount()
    opt = node._optional_inputs
    if opt > 0 and total_inputs >= opt:
        inputs_str = f"{total_inputs - opt}+{opt}"
    else:
        inputs_str = str(total_inputs)

    if total_inputs != 1 or opt > 0 or node._has_explicit_inputs:
        lines.append(f"{indent}inputs {inputs_str}")

    # 2. Emit preserved raw entries (or updated values when dirty).
    emitted_keys: Set[str] = {"inputs"}
    for entry in node._raw_knobs:
        if entry.key == "inputs":
            continue
        if entry.deleted:
            emitted_keys.add(entry.key)
            continue
        if entry.key == "__raw__":
            for raw in entry.raw_lines:
                lines.append(raw)
            continue
        if not entry.dirty and entry.raw_lines:
            # Re-indent first line cleanly while preserving multi-line continuation.
            first = entry.raw_lines[0].lstrip(" \t")
            lines.append(f"{indent}{first}")
            for cont in entry.raw_lines[1:]:
                lines.append(cont)
            emitted_keys.add(entry.key)
        elif entry.key in node._knobs and entry.key not in emitted_keys:
            lines.append(_emitKnobLine(indent, entry.key, node._knobs[entry.key]))
            emitted_keys.add(entry.key)

    # 3. Emit any newly added knobs not present in _raw_knobs.
    for key, value in node._knobs.items():
        if key in emitted_keys:
            continue
        if value is None:
            continue
        lines.append(_emitKnobLine(indent, key, value))
        emitted_keys.add(key)

    return lines


def _topologicalSortChildren(children: List[Node]) -> List[Node]:
    """Topologically sort container children while preserving original relative order."""
    if not children:
        return []

    child_set = set(children)
    order_index = {node: idx for idx, node in enumerate(children)}

    # Build in-degree & adjacency within this container.
    deps: Dict[Node, Set[Node]] = {node: set() for node in children}
    dependents: Dict[Node, List[Node]] = {node: [] for node in children}

    for node in children:
        for inp in node.inputs():
            if inp in child_set and inp not in deps[node]:
                deps[node].add(inp)
                dependents[inp].append(node)
        # Clone must come after its source node.
        if node._source_node and node._source_node in child_set:
            src = node._source_node
            if src not in deps[node]:
                deps[node].add(src)
                dependents[src].append(node)

    in_degree = {node: len(deps[node]) for node in children}
    ready = sorted([n for n, d in in_degree.items() if d == 0], key=lambda n: order_index[n])
    result: List[Node] = []

    while ready:
        current = ready.pop(0)
        result.append(current)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                ready.append(nxt)
                ready.sort(key=lambda n: order_index[n])

    # Fallback if any unexpected cycle exists.
    if len(result) < len(children):
        seen = set(result)
        for node in children:
            if node not in seen:
                result.append(node)
    return result


def _serializeContainer(container: Node, indent_level: int = 0) -> List[str]:
    """Serialize all children inside a container using Nuke's Tcl stack machine."""
    lines: List[str] = []
    indent = " " * indent_level
    body_indent = " " * (indent_level + 1)

    ordered = _topologicalSortChildren(list(container.children()))
    if not ordered:
        return lines

    child_set = set(ordered)

    # Count how many times each node is consumed as an input or clone source.
    ref_counts: Dict[Node, int] = {n: 0 for n in ordered}
    for n in ordered:
        for inp in n.inputSlots():
            if inp is not None and inp in child_set:
                ref_counts[inp] += 1
        if n._source_node and n._source_node in child_set:
            ref_counts[n._source_node] += 1

    # Map nodes that need a `set N<id> [stack 0]` variable.
    var_names: Dict[Node, str] = {}
    var_counter = 0

    def ensureVar(target: Node) -> str:
        nonlocal var_counter
        if target not in var_names:
            var_names[target] = f"N{var_counter}"
            var_counter += 1
        return var_names[target]

    stack: List[Optional[Node]] = []

    for idx, node in enumerate(ordered):
        slots = list(node.inputSlots())
        k = len(slots)

        # Push inputs from index k-1 down to 0 so index 0 ends up on top of stack.
        # If top of stack already equals slots[k - 1] (and we only need that 1 or bottom match),
        # we can reuse it without re-pushing.
        start_slot = k - 1
        if k > 0 and stack and stack[-1] is slots[k - 1] and slots[k - 1] is not None:
            # Consume the top of stack directly for the deepest slot.
            stack.pop()
            start_slot = k - 2

        for slot_idx in range(start_slot, -1, -1):
            inp = slots[slot_idx]
            if inp is None:
                lines.append(f"{indent}push 0")
            else:
                var = ensureVar(inp)
                lines.append(f"{indent}push ${var}")

        # Emit node opening.
        if node._source_node and node._source_node in child_set:
            src_var = ensureVar(node._source_node)
            lines.append(f"{indent}clone ${src_var} {{")
            # Clones only emit instance-specific knobs like xpos, ypos, selected.
            for k_name in ("xpos", "ypos", "selected"):
                if k_name in node._knobs and node._knobs[k_name] is not None:
                    lines.append(_emitKnobLine(body_indent, k_name, node._knobs[k_name]))
            lines.append(f"{indent}}}")
        else:
            lines.append(f"{indent}{node.Class()} {{")
            lines.extend(_serializeNodeBody(node, body_indent))
            lines.append(f"{indent}}}")

        stack.append(node)

        # Decide whether we need `set N<id> [stack 0]` right after this node.
        next_node = ordered[idx + 1] if idx + 1 < len(ordered) else None
        next_slots = list(next_node.inputSlots()) if next_node else []
        directly_consumed_next = (
            bool(next_slots)
            and next_slots[-1] is node
            and ref_counts[node] == 1
        )

        needs_var = (
            node in var_names
            or ref_counts[node] > 1
            or (ref_counts[node] == 1 and not directly_consumed_next)
            or bool(node._clones)
        )
        if needs_var:
            var = ensureVar(node)
            lines.append(f"{indent}set {var} [stack 0]")

        # Recursively emit Group / Gizmo / VariableGroup internals.
        if (
            node.Class() in _GROUP_CLASSES
            or (node.Class() == "LiveGroup" and node.knob("modified"))
            or node.children()
        ) and node.Class() not in ROOT_NODE_CLASSES:
            lines.extend(_serializeContainer(node, indent_level + 1))
            lines.append(f"{indent}end_group")

    return lines


def serializeNk(root: Node) -> str:
    """Serialize a Root Node and its entire hierarchy into a Nuke .nk script string."""
    lines: List[str] = []

    if root.preamble_lines:
        lines.extend(root.preamble_lines)
    else:
        lines.append("version 14.0 v6")

    lines.append(f"{root.Class()} {{")
    lines.extend(_serializeNodeBody(root, " "))
    lines.append("}")

    lines.extend(_serializeContainer(root, indent_level=0))

    if root.postamble_lines:
        lines.extend(root.postamble_lines)

    return "\n".join(lines) + "\n"


def serializeSelection(nodes: List[Node]) -> str:
    """Serialize a list of nodes into Nuke clipboard format (`set cut_paste_input [stack 0]`)."""
    if not nodes:
        return ""
    temp_root = Node("Root", {"inputs": 0})
    ordered = _topologicalSortChildren(list(nodes))
    node_set = set(ordered)

    # Temporarily emit using a synthetic container without mutating original parents.
    lines = ["set cut_paste_input [stack 0]", "version 14.0 v6"]
    var_names: Dict[Node, str] = {}
    var_counter = 0

    def ensureVar(target: Node) -> str:
        nonlocal var_counter
        if target not in var_names:
            var_names[target] = f"N{var_counter}"
            var_counter += 1
        return var_names[target]

    ref_counts: Dict[Node, int] = {n: 0 for n in ordered}
    for n in ordered:
        for inp in n.inputSlots():
            if inp is not None and inp in node_set:
                ref_counts[inp] += 1

    stack: List[Optional[Node]] = []
    for idx, node in enumerate(ordered):
        slots = list(node.inputSlots())
        k = len(slots)
        start_slot = k - 1
        if k > 0 and stack and stack[-1] is slots[k - 1] and slots[k - 1] in node_set:
            stack.pop()
            start_slot = k - 2

        for slot_idx in range(start_slot, -1, -1):
            inp = slots[slot_idx]
            if inp is not None and inp in node_set:
                lines.append(f"push ${ensureVar(inp)}")
            elif slot_idx == 0 and idx == 0:
                lines.append("push $cut_paste_input")
            else:
                lines.append("push 0")

        lines.append(f"{node.Class()} {{")
        lines.extend(_serializeNodeBody(node, " "))
        lines.append("}")
        stack.append(node)

        next_node = ordered[idx + 1] if idx + 1 < len(ordered) else None
        next_slots = list(next_node.inputSlots()) if next_node else []
        directly_consumed = (
            bool(next_slots) and next_slots[-1] is node and ref_counts[node] == 1
        )
        if node in var_names or ref_counts[node] > 1 or (
            ref_counts[node] == 1 and not directly_consumed
        ):
            lines.append(f"set {ensureVar(node)} [stack 0]")

        if (
            node.Class() in _GROUP_CLASSES or node.children()
        ) and node.Class() not in ROOT_NODE_CLASSES:
            lines.extend(_serializeContainer(node, indent_level=1))
            lines.append("end_group")

    del temp_root
    return "\n".join(lines) + "\n"


def saveNk(root: Node, file_path: str, create_backup: bool = False) -> None:
    """Atomically write the serialized .nk script to `file_path` using LF line endings."""
    abs_path = os.path.abspath(file_path)
    target_dir = os.path.dirname(abs_path)
    os.makedirs(target_dir, exist_ok=True)

    if create_backup and os.path.exists(abs_path):
        bak_path = abs_path + ".bak"
        shutil.copy2(abs_path, bak_path)

    content = serializeNk(root)

    fd, tmp_path = tempfile.mkstemp(prefix=".nkview_", suffix=".tmp", dir=target_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_path, abs_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
