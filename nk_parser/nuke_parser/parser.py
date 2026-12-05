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

import collections
import copy
from dataclasses import dataclass, field
from enum import Enum, auto
import functools
import json
import os
import re
from typing import Any, Dict, Generator, List, Optional, Set, Tuple, Union

from nuke_parser.stack import Stack

GizmoNameStr = str

_NODE_OPEN_RE = re.compile(r"(?P<type>[\w\.]+)\s\{$")
_NODE_CLOSE_RE = re.compile(r"^\s*\}$")
_BRANCH_STACK_RE = re.compile(r"^\s*set (?P<key>\w+) \[stack \d+\]")
_PUSH_RE = re.compile(r"^\s*push \$(?P<key>\w+)")
_PUSH_ZERO_RE = re.compile(r"^\s*push 0\s*$")
_END_GROUP_RE = re.compile(r"^\s*end_group\s*$")
_VERSION_RE = re.compile(r"version[ ]+(?P<version>[\d\.]+([ ]v\d)?)")
_CLONE_RE = re.compile(r"^\s*clone \$(?P<key>\w+)\s\{")
_NODE_KNOB_RE = re.compile(r"^\s*(?P<key>[\w_\.]+)[ ]+(?P<value>(:?\"|\w|\{|-|/).*)")
_BINARY_RE = re.compile(r"[0-9a-fA-F;]{100,}")
_INPUTS_RE = re.compile(r"^\s*(\d+)(?:\+(\d+))?\s*$")

_GROUP_NODE_CLASSES = ("Group", "Gizmo", "VariableGroup")
ROOT_NODE_CLASSES = ("Root", "LiveGroupInfo")

_DEFAULT_KNOB_VALUES = {1: "", 2: "", 3: 0, 4: "", 7: 0, 6: False, 26: ""}

_KEYWORDS = (
    "-INVISIBLE",
    "+INVISIBLE",
    "-DISABLED",
    "+DISABLED",
    "-NO_ANIMATION",
    "+NO_ANIMATION",
    "-SLIDER",
    "+SLIDER",
    "-STORE_INTEGER",
    "+STORE_INTEGER",
    "-STARTLINE",
    "+STARTLINE",
    "-HIDDEN",
    "+HIDDEN",
)


class LexType(Enum):
    Literal = auto()
    Delimiter = auto()
    Keyword = auto()


@dataclass
class Tok:
    lex: LexType
    value: Any


@dataclass
class RawKnobEntry:
    """Lossless raw knob lines preserved from the .nk script."""

    key: str
    raw_lines: List[str] = field(default_factory=list)
    dirty: bool = False
    deleted: bool = False


def parseInputsSpec(value: Any) -> Tuple[int, int]:
    """Parse Nuke inputs knob value like '2', 2, or '2+1' safely without eval.

    Returns:
        Tuple of (total_inputs, optional_inputs).
    """
    if value is None:
        return 1, 0
    if isinstance(value, int):
        return max(0, value), 0
    match = _INPUTS_RE.match(str(value))
    if not match:
        return 1, 0
    base = int(match.group(1))
    opt = int(match.group(2) or 0)
    return base + opt, opt


def lexer(string: str) -> Generator[Tok, None, None]:
    i = 0
    n = len(string)

    def is_whitespace(c: str) -> bool:
        return c in " \t\n\r"

    def is_delimiter(c: str) -> bool:
        return c in "{}"

    while i < n:
        c = string[i]

        if is_whitespace(c):
            i += 1
            continue

        if is_delimiter(c):
            yield Tok(LexType.Delimiter, c)
            i += 1
            continue

        if c == '"':
            i += 1
            start = i
            while i < n and string[i] != '"':
                i += 1
            yield Tok(LexType.Literal, string[start:i])
            i += 1
            continue

        start = i
        while i < n and not is_whitespace(string[i]) and not is_delimiter(string[i]):
            i += 1
        word = string[start:i]

        if word in _KEYWORDS:
            yield Tok(LexType.Keyword, word)
        else:
            try:
                value: Any = int(word)
            except ValueError:
                try:
                    value = float(word)
                except ValueError:
                    value = word

            yield Tok(LexType.Literal, value)


class Node:
    """Class representing nuke nodes with full graph mutation and lossless serialization support."""

    def __init__(self, class_: str, knobs: Optional[dict] = None):
        knobs = knobs or {}
        self._knobs: Dict[str, Any] = {
            "inputs": 1,
        }
        self._knobs.update(knobs)
        self._class = class_

        total_inputs, opt_inputs = parseInputsSpec(self._knobs.get("inputs", 1))
        self._optional_inputs: int = opt_inputs
        self._inputs: List[Optional[Node]] = [None] * total_inputs
        self._outputs: List[Node] = []
        self._children: List[Node] = []
        self._parent: Optional[Node] = None

        self._is_gizmo = False
        self._clone_suffix = self._knobs.pop("__clone__", "")
        self._source_node: Optional[Node] = self._knobs.pop("__source__", None)
        self._clones: List[Node] = []
        if self._source_node:
            self._source_node._clones.append(self)

        # Lossless raw lines captured during parsing.
        self._raw_knobs: List[RawKnobEntry] = self._knobs.pop("__raw_knobs__", [])
        self._has_explicit_inputs: bool = self._knobs.pop(
            "__has_explicit_inputs__", "inputs" in knobs
        )
        self.preamble_lines: List[str] = []
        self.postamble_lines: List[str] = []

    def __repr__(self) -> str:
        return f"{type(self).__name__}(name='{self.name()}', Class='{self._class}')"

    def isClone(self) -> bool:
        return bool(self._source_node or self._clones)

    def setDisable(self, value: bool) -> None:
        self.setKnob("disable", bool(value))
        if self._source_node:
            self._source_node.setDisable(value)
        for node in self._clones:
            node.setKnob("disable", bool(value))

    def disable(self) -> bool:
        val = self._knobs.get("disable", False)
        if isinstance(val, str):
            return val.lower() in ("true", "1", "yes")
        return bool(val)

    def Class(self) -> str:
        return self._class

    def parent(self) -> Optional[Node]:
        return self._parent

    def root(self) -> Node:
        node = self
        while node.parent():
            node = node.parent()
        return node

    def name(self) -> str:
        return str(self._knobs.get("name", ""))

    def setName(self, new_name: str) -> None:
        self.setKnob("name", new_name)

    def nodeName(self) -> str:
        return (
            self.name()
            if self.Class() not in ROOT_NODE_CLASSES
            else "Root"
        )

    def fullName(self) -> str:
        node: Optional[Node] = self
        path: List[str] = []
        while node and node.Class() not in ROOT_NODE_CLASSES:
            path.insert(0, node.name())
            node = node.parent()
        return ".".join(path)

    def _addChild(self, child: Node) -> None:
        self._children.append(child)
        child._parent = self

    def addChild(self, child: Node, index: Optional[int] = None) -> None:
        """Add a child node to this container (Root or Group)."""
        if child in self._children:
            return
        if index is None:
            self._children.append(child)
        else:
            self._children.insert(index, child)
        child._parent = self

    def removeChild(self, child: Node) -> None:
        """Remove a child node, cleaning up connections and clone links."""
        if child not in self._children:
            return

        # Promote first surviving clone if this node was a clone source.
        if child._clones:
            new_source = child._clones.pop(0)
            new_source._source_node = None
            new_source._clone_suffix = ""
            new_source._clones = list(child._clones)
            for c in new_source._clones:
                c._source_node = new_source
            child._clones.clear()
        elif child._source_node and child in child._source_node._clones:
            child._source_node._clones.remove(child)
            child._source_node = None

        child.disconnectAll()
        self._children.remove(child)
        child._parent = None

    def children(self) -> Tuple[Node, ...]:
        return tuple(self._children)

    def inputSlots(self) -> Tuple[Optional[Node], ...]:
        """Return exact input slots including None for disconnected indices."""
        return tuple(self._inputs)

    def inputCount(self) -> int:
        return len(self._inputs)

    def input(self, i: int) -> Optional[Node]:
        if 0 <= i < len(self._inputs):
            return self._inputs[i]
        return None

    def inputs(self) -> Tuple[Node, ...]:
        """Get connected non-None inputs (backward-compatible)."""
        return tuple(filter(None, self._inputs))

    def outputs(self) -> Tuple[Node, ...]:
        """Get connected downstream nodes."""
        return tuple(self._outputs)

    def isGizmo(self) -> bool:
        return self._class == "gizmo" or self._is_gizmo

    def _syncInputsKnob(self) -> None:
        total = len(self._inputs)
        if self._optional_inputs > 0 and total >= self._optional_inputs:
            base = total - self._optional_inputs
            self._knobs["inputs"] = f"{base}+{self._optional_inputs}"
        else:
            self._knobs["inputs"] = total
        self._has_explicit_inputs = True

    def ensureInputSlot(self, i: int) -> None:
        while len(self._inputs) <= i:
            self._inputs.append(None)
        self._syncInputsKnob()

    def setInput(self, i: int, node: Optional[Node], allow_grow: bool = True) -> None:
        """Connect `node` into input slot `i` (or disconnect if `node` is None)."""
        if i < 0:
            raise IndexError(f"Input index {i} cannot be negative")
        if i >= len(self._inputs):
            if not allow_grow:
                raise IndexError(f"Input index {i} out of range ({len(self._inputs)})")
            self.ensureInputSlot(i)

        old_input = self._inputs[i]
        self._inputs[i] = node

        # Remove self from old_input._outputs only if no other slot still references old_input.
        if old_input is not None and old_input not in self._inputs:
            if self in old_input._outputs:
                old_input._outputs.remove(self)

        if node is not None and self not in node._outputs:
            node._outputs.append(self)

        self._syncInputsKnob()

    def disconnectInput(self, i: int) -> None:
        if 0 <= i < len(self._inputs):
            self.setInput(i, None, allow_grow=False)

    def disconnectAll(self) -> None:
        """Disconnect all incoming and outgoing wires of this node."""
        for i in range(len(self._inputs)):
            self.setInput(i, None, allow_grow=False)
        for out_node in list(self._outputs):
            for idx, inp in enumerate(list(out_node._inputs)):
                if inp is self:
                    out_node.setInput(idx, None, allow_grow=False)

    def trimTrailingEmptyInputs(self, min_inputs: int = 0) -> None:
        while len(self._inputs) > min_inputs and self._inputs[-1] is None:
            self._inputs.pop()
        self._syncInputsKnob()

    def knobs(self) -> Dict[str, Any]:
        return copy.deepcopy(self._knobs)

    def editableKnobs(self) -> Dict[str, Any]:
        """Return user-editable knobs (excluding internal/inputs metadata)."""
        return {
            k: copy.deepcopy(v)
            for k, v in self._knobs.items()
            if k not in ("inputs",)
        }

    def knob(self, name: str, default: Any = None) -> Any:
        return self._knobs.get(name, default)

    def setKnob(self, name: str, value: Any) -> None:
        """Set a knob value and mark any matching raw entry dirty for serialization."""
        self._knobs[name] = value
        if name == "inputs":
            total, opt = parseInputsSpec(value)
            self._optional_inputs = opt
            while len(self._inputs) < total:
                self._inputs.append(None)
            while len(self._inputs) > total:
                self.setInput(len(self._inputs) - 1, None, allow_grow=False)
                self._inputs.pop()
            self._has_explicit_inputs = True
            return

        found = False
        for entry in self._raw_knobs:
            if entry.key == name and not entry.deleted:
                entry.dirty = True
                found = True
        if not found:
            self._raw_knobs.append(RawKnobEntry(key=name, raw_lines=[], dirty=True))

    def removeKnob(self, name: str) -> None:
        """Remove a knob from the node."""
        self._knobs.pop(name, None)
        for entry in self._raw_knobs:
            if entry.key == name:
                entry.deleted = True
                entry.dirty = True

    def ypos(self) -> Union[int, None]:
        val = self._knobs.get("ypos")
        return int(round(val)) if isinstance(val, (int, float)) else None

    def xpos(self) -> Union[int, None]:
        val = self._knobs.get("xpos")
        return int(round(val)) if isinstance(val, (int, float)) else None

    def setXpos(self, value: Union[int, float]) -> None:
        self.setKnob("xpos", int(round(value)))

    def setYpos(self, value: Union[int, float]) -> None:
        self.setKnob("ypos", int(round(value)))

    def hasKnob(self, name: str) -> bool:
        return name in self._knobs

    def _allNodes(self) -> Generator[Node, None, None]:
        def travers(node: Node) -> Generator[Node, None, None]:
            yield node
            for _child in node.children():
                yield from travers(_child)

        for child in self.children():
            yield from travers(child)

    def allNodes(
        self, filters: Optional[Union[str, Tuple[str, ...]]] = tuple()
    ) -> Tuple[Node, ...]:
        filters = (filters,) if isinstance(filters, str) else filters
        return tuple(
            node
            for node in self._allNodes()
            if not filters or node.Class() in filters
        )

    def path(self) -> str:
        node: Optional[Node] = self
        path = ""
        while node:
            name = node.nodeName()
            path = "/" + name + path
            node = node.parent()
        return path + self._clone_suffix


def wouldCreateCycle(source: Node, target: Node) -> bool:
    """Return True if connecting `source -> target` would introduce a cycle."""
    if source is target:
        return True
    visited: Set[Node] = set()
    stack = [source]
    while stack:
        current = stack.pop()
        if current is target:
            return True
        if current in visited:
            continue
        visited.add(current)
        for inp in current.inputs():
            stack.append(inp)
    return False


def uniqueNodeName(parent: Node, base_class: str) -> str:
    """Generate a unique Nuke-style node name within `parent`."""
    existing = {child.name() for child in parent.children()}
    idx = 1
    clean_base = re.sub(r"\d+$", "", base_class) or base_class
    while f"{clean_base}{idx}" in existing:
        idx += 1
    return f"{clean_base}{idx}"


_MULTI_INPUT_DEFAULTS = {
    "Merge2": 2,
    "MergeExpression": 2,
    "ChannelMerge": 2,
    "Keymix": 3,
    "Copy": 2,
    "Switch": 2,
    "Dissolve": 2,
    "ContactSheet": 2,
    "AppendClip": 2,
    "Scene": 1,
    "ScanlineRender": 3,
    "Viewer": 1,
    "Group": 1,
    "Read": 0,
    "DeepRead": 0,
    "ReadGeo2": 0,
    "Constant": 0,
    "CheckerBoard2": 0,
    "ColorBars": 0,
    "ColorWheel": 0,
    "Camera3": 0,
    "Camera4": 0,
    "BackdropNode": 0,
    "StickyNote": 0,
    "Input": 0,
}


def createNode(
    class_: str,
    name: Optional[str] = None,
    parent: Optional[Node] = None,
    xpos: int = 0,
    ypos: int = 0,
    knobs: Optional[dict] = None,
) -> Node:
    """Factory to create a new Node and optionally attach it to a parent container."""
    node_knobs: Dict[str, Any] = {
        "inputs": _MULTI_INPUT_DEFAULTS.get(class_, 1),
        "xpos": int(round(xpos)),
        "ypos": int(round(ypos)),
    }
    if class_ == "BackdropNode":
        node_knobs.setdefault("bdwidth", 260)
        node_knobs.setdefault("bdheight", 180)
        node_knobs.setdefault("label", "")
    elif class_ == "StickyNote":
        node_knobs.setdefault("label", "Note")

    if knobs:
        node_knobs.update(knobs)

    if name:
        node_knobs["name"] = name
    elif parent is not None:
        node_knobs["name"] = uniqueNodeName(parent, class_)
    else:
        node_knobs["name"] = f"{class_}1"

    node = Node(class_, node_knobs)
    if parent is not None:
        parent.addChild(node)
    return node


def decodeKnob(value: str) -> Any:
    """Decode string knob value into Python type when possible."""
    value = value.replace("\\n", "\n").replace("\\", "")
    try:
        result = json.loads(value)
        return result if not isinstance(result, dict) else value
    except json.JSONDecodeError:
        return value


def parseUserKnob(knobs: Dict[str, Any], string: str) -> None:
    """Parse user knob."""
    options: Dict[str, Any] = {}
    parse_menu_items = False
    last_tok = None

    for i, tok in enumerate(lexer(string)):
        if parse_menu_items:
            if tok.lex == LexType.Delimiter:
                parse_menu_items = False
                continue
            options.setdefault("value", tok.value)
            options.setdefault("menuitems", []).append(tok.value)
        elif isinstance(tok.value, int):
            options.setdefault("knob_type", tok.value)
        elif last_tok and last_tok.value == "l":
            options.setdefault("label", tok.value)
        elif last_tok and last_tok.value == "M" and tok.lex == LexType.Delimiter:
            parse_menu_items = True
        elif last_tok and last_tok.value == "T":
            options["value"] = tok.value
        elif i == 2 and tok.lex == LexType.Literal:
            options.setdefault("name", tok.value)

        last_tok = tok

    if "value" not in options:
        if options.get("knob_type") in _DEFAULT_KNOB_VALUES:
            options["value"] = _DEFAULT_KNOB_VALUES[options["knob_type"]]
        else:
            return

    if "name" in options:
        knobs[options["name"]] = options["value"]


def _count_unquoted_braces(line: str) -> int:
    """Return net `{` minus `}` brace delta on a line."""
    return line.count("{") - line.count("}")


def _parseNk(file_path: str, gizmos: Optional[dict] = None) -> Node:
    """Parse nuke script and return root node."""
    gizmos = gizmos or {}

    with open(file_path, encoding="utf-8-sig", errors="replace") as file:
        raw_lines = file.readlines()

    return parseNkString("".join(raw_lines), file_path=file_path, gizmos=gizmos)


def parseNkString(
    text: str, file_path: str = "", gizmos: Optional[dict] = None
) -> Node:
    """Parse Nuke script text into a Root Node."""
    gizmos = gizmos or {}
    lines = iter(text.splitlines(keepends=True))

    main_stack = Stack[Optional[Node]]()
    node_map: Dict[str, Optional[Node]] = {}
    knobs: Dict[str, Any] = {}
    raw_knobs: List[RawKnobEntry] = []
    has_explicit_inputs = False
    class_ = ""
    parents_stack = Stack[Node]()
    clone_map = collections.defaultdict(int)
    preamble_lines: List[str] = []
    seen_root = False

    if file_path.endswith(".gizmo"):
        root = Node("Root", {})
        parents_stack.push(root)
        main_stack.push(root)
        seen_root = True

    for line in lines:
        stripped_line = line.rstrip("\r\n")

        if not seen_root and not class_:
            open_match = _NODE_OPEN_RE.search(line)
            if open_match:
                seen_root = True
                if open_match.group("type") not in ROOT_NODE_CLASSES and parents_stack.empty():
                    synth_root = Node("Root", {})
                    synth_root.preamble_lines = preamble_lines
                    parents_stack.push(synth_root)
            elif not (
                _PUSH_ZERO_RE.match(line)
                or _BRANCH_STACK_RE.search(line)
                or _PUSH_RE.search(line)
            ):
                # Capture preamble lines (including multi-line define_window_layout_xml).
                preamble_lines.append(stripped_line)
                if "{" in line and "}" not in line:
                    brace_depth = _count_unquoted_braces(line)
                    while brace_depth > 0:
                        try:
                            nxt = next(lines)
                        except StopIteration:
                            break
                        brace_depth += _count_unquoted_braces(nxt)
                        preamble_lines.append(nxt.rstrip("\r\n"))
                continue

        if class_:
            if _NODE_CLOSE_RE.search(line):
                knobs["__raw_knobs__"] = raw_knobs
                knobs["__has_explicit_inputs__"] = has_explicit_inputs
                nk_node = Node(class_, knobs)
                if nk_node.Class() in ROOT_NODE_CLASSES:
                    nk_node.preamble_lines = preamble_lines

                class_ = ""
                knobs = {}
                raw_knobs = []
                has_explicit_inputs = False

                total_inputs = nk_node.inputCount()
                for index in range(total_inputs):
                    node = main_stack.pop()
                    nk_node.setInput(index, node, allow_grow=False)

                if gizmos.get(nk_node.Class()):
                    nk_node._children.extend(
                        copy.deepcopy(gizmos[nk_node.Class()].children())
                    )
                    nk_node._is_gizmo = True

                if nk_node.Class() == "LiveGroup":
                    _parseLiveGroup(nk_node, gizmos)

                main_stack.push(nk_node)
                if nk_node.Class() in ROOT_NODE_CLASSES:
                    parents_stack.push(nk_node)
                    seen_root = True
                    continue

                if parents_stack.empty():
                    synth_root = Node("Root", {})
                    synth_root.preamble_lines = preamble_lines
                    parents_stack.push(synth_root)
                    seen_root = True

                parents_stack.peek()._addChild(nk_node)
                if nk_node.Class() in _GROUP_NODE_CLASSES or (
                    nk_node.Class() == "LiveGroup" and nk_node.knob("modified")
                ):
                    parents_stack.push(nk_node)
                continue

            if _BINARY_RE.search(line):
                raw_knobs.append(RawKnobEntry(key="__raw__", raw_lines=[stripped_line]))
                continue

            match = _NODE_KNOB_RE.search(line)
            if match:
                key = match.group("key")
                value = match.group("value")
                entry_lines = [stripped_line]

                if not value.startswith(("{", '"')):
                    if key == "inputs":
                        has_explicit_inputs = True
                        knobs[key] = value.strip()
                    else:
                        knobs[key] = decodeKnob(value)
                    raw_knobs.append(RawKnobEntry(key=key, raw_lines=entry_lines))
                    continue

                string = value
                if value.startswith('"'):
                    count = value.count('"') - value.count('\\"')
                    while count % 2 != 0:
                        try:
                            nxt = next(lines)
                        except StopIteration:
                            break
                        count += nxt.count('"') - nxt.count('\\"')
                        string += nxt
                        entry_lines.append(nxt.rstrip("\r\n"))
                    string = f"{string[1:-1]}" if len(string) > 1 else string
                elif value.startswith("{"):
                    count = _count_unquoted_braces(value)
                    while count > 0:
                        try:
                            nxt = next(lines)
                        except StopIteration:
                            break
                        count += _count_unquoted_braces(nxt)
                        string += nxt
                        entry_lines.append(nxt.rstrip("\r\n"))

                raw_knobs.append(RawKnobEntry(key=key, raw_lines=entry_lines))
                if key == "addUserKnob" and os.getenv("NK_PARSER_EXPERIMENTAL"):
                    parseUserKnob(knobs, string)
                    continue
                knobs[key] = decodeKnob(string)
                continue

            # Preserve any unrecognized/comment/blank line inside node block.
            raw_knobs.append(RawKnobEntry(key="__raw__", raw_lines=[stripped_line]))
            continue

        # Outside of a node definition: stack / group / node-open statements.
        if _PUSH_ZERO_RE.match(line):
            main_stack.push(None)
            continue

        if _BINARY_RE.search(line):
            continue

        branch_match = _BRANCH_STACK_RE.search(line)
        if branch_match:
            key = branch_match.group("key")
            if key == "cut_paste_input":
                if parents_stack.empty():
                    parents_stack.push(Node("Root", {}))
                continue
            node_map[key] = main_stack.peek()
            continue

        push_match = _PUSH_RE.search(line)
        if push_match:
            key = push_match.group("key")
            main_stack.push(node_map.get(key))
            continue

        if _END_GROUP_RE.match(line):
            node_to_find = parents_stack.peek()
            node = main_stack.pop()
            while node != node_to_find and not main_stack.empty():
                node = main_stack.pop()
            main_stack.push(node_to_find)
            parents_stack.pop()
            continue

        clone_match = _CLONE_RE.search(line)
        if clone_match:
            key = clone_match.group("key")
            node_to_clone = node_map.get(key)
            if node_to_clone:
                class_ = node_to_clone.Class()
                knobs = copy.deepcopy(node_to_clone._knobs)
                knobs.pop("inputs", None)
                clone_map[key] += 1
                knobs["__clone__"] = f"_{clone_map[key]}"
                knobs["__source__"] = node_to_clone
                raw_knobs = []
                has_explicit_inputs = False
            continue

        open_match = _NODE_OPEN_RE.search(line)
        if open_match:
            class_ = open_match.group("type")
            raw_knobs = []
            has_explicit_inputs = False
            if gizmos.get(class_):
                knobs.update(gizmos[class_].knobs())
            if class_ == "Gizmo" and file_path:
                knobs["name"] = os.path.splitext(os.path.basename(file_path))[0]
            continue

    if parents_stack.empty():
        root = Node("Root", {})
        root.preamble_lines = preamble_lines
        return root

    # Return bottom-most root.
    while len(parents_stack._items) > 1:
        parents_stack.pop()
    return parents_stack.pop()


def _parseLiveGroup(live_group: Node, gizmos: Dict[str, Node]) -> None:
    file_knob = live_group.knob("file")
    if not file_knob or not os.path.isfile(str(file_knob)):
        return

    try:
        root = _parseNk(str(file_knob), gizmos)
    except OSError:
        return
    for child in root.children():
        live_group._addChild(child)

    root._children = []
    del root


def _gizmoPaths() -> List[str]:
    gizmo_paths: List[str] = []
    for nuke_path in os.getenv("NUKE_PATH", "").split(os.path.pathsep):
        if not nuke_path or not os.path.isdir(nuke_path):
            continue
        for root, _, files in os.walk(nuke_path):
            for file in files:
                if file.endswith(".gizmo"):
                    gizmo_paths.append(os.path.join(root, file))
    return gizmo_paths


@functools.lru_cache()
def _parseGizmos() -> Dict[GizmoNameStr, Node]:
    gizmos: Dict[GizmoNameStr, Node] = {}
    for gizmo_path in _gizmoPaths():
        try:
            root = _parseNk(gizmo_path)
        except Exception:
            continue
        if not root:
            continue
        for gizmo in root.children():
            gizmos[gizmo.name()] = gizmo
            gizmos[f"{gizmo.name()}.gizmo"] = gizmo
    return gizmos


def parseNk(file_path: str) -> Node:
    """Parse nuke script and return root node."""
    return _parseNk(file_path, _parseGizmos())
