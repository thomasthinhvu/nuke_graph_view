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

from dataclasses import dataclass, field
import re
from typing import Dict, List, Set, Tuple

from nuke_parser.parser import Node
from nuke_parser.serializer import _serializeNodeBody

_OFX_PREFIXES = ("OFX",)
_OFX_CLASSES = frozenset(
    {
        "BlinkScript",
        "OpticalFlares",
        "NukeWrapper",
        "FurnaceCore",
        "C_CameraSolver",
        "C_Stitcher",
    }
)
_GPU_HEAVY_CLASSES = frozenset(
    {
        "CopyCat",
        "Inference",
        "Denoise2",
        "VectorGenerator",
        "CameraTracker",
        "CameraTrackerPointCloud",
        "ZDefocus2",
        "Kronos",
        "SmartVector",
        "MotionBlur3D",
        "ScanlineRender",
        "DeepRecolor",
        "DeepHoldout2",
        "DeepMerge",
    }
)

_COORD_LIMIT = 500_000
_HUGE_BLOCK_BYTES = 100_000


@dataclass
class SuspectFinding:
    """Represents a potentially problematic or crash-inducing node in a .nk script."""

    node: Node
    category: str  # "ofx_plugin", "gpu_heavy", "huge_block", "broken_coords", "duplicate_name"
    severity: str  # "high", "medium", "low"
    reason: str
    size_bytes: int = 0


@dataclass
class ScriptDiffResult:
    """Comparison result between two parsed .nk Root nodes."""

    added: Set[str] = field(default_factory=set)
    removed: List[Node] = field(default_factory=list)
    modified: Dict[str, List[str]] = field(default_factory=dict)
    unchanged: Set[str] = field(default_factory=set)


def estimateNodeBytes(node: Node) -> int:
    """Estimate serialized byte size of a node's body."""
    return sum(len(line) + 1 for line in _serializeNodeBody(node, " "))


def scanScript(root: Node) -> List[SuspectFinding]:
    """Scan all nodes under `root` for common Nuke crash suspects and anomalies."""
    findings: List[SuspectFinding] = []
    seen_sibling_names: Dict[Node, Set[str]] = {}

    for node in root.allNodes():
        cls = node.Class()
        size_bytes = estimateNodeBytes(node)

        # 1. OFX / Third-party / Gizmo
        if (
            cls.startswith(_OFX_PREFIXES)
            or cls in _OFX_CLASSES
            or node.isGizmo()
            or "uk.co." in cls
            or "com." in cls
        ):
            findings.append(
                SuspectFinding(
                    node=node,
                    category="ofx_plugin",
                    severity="high",
                    reason=f"External/OFX/Gizmo node ({cls})",
                    size_bytes=size_bytes,
                )
            )

        # 2. Heavy GPU / AI / Deep nodes
        elif cls in _GPU_HEAVY_CLASSES or cls.startswith("Deep"):
            findings.append(
                SuspectFinding(
                    node=node,
                    category="gpu_heavy",
                    severity="medium",
                    reason=f"Heavy GPU/AI/Deep node ({cls})",
                    size_bytes=size_bytes,
                )
            )

        # 3. Oversized raw block (corrupt RotoPaint / binary blobs)
        if size_bytes > _HUGE_BLOCK_BYTES:
            findings.append(
                SuspectFinding(
                    node=node,
                    category="huge_block",
                    severity="high",
                    reason=f"Oversized node data ({size_bytes // 1024} KB)",
                    size_bytes=size_bytes,
                )
            )

        # 4. Extreme or corrupt coordinates
        x, y = node.xpos(), node.ypos()
        if (x is not None and abs(x) > _COORD_LIMIT) or (
            y is not None and abs(y) > _COORD_LIMIT
        ):
            findings.append(
                SuspectFinding(
                    node=node,
                    category="broken_coords",
                    severity="high",
                    reason=f"Extreme coordinates ({x}, {y})",
                    size_bytes=size_bytes,
                )
            )

        # 5. Duplicate sibling names
        parent = node.parent()
        if parent is not None:
            names = seen_sibling_names.setdefault(parent, set())
            nm = node.name()
            if nm and nm in names:
                findings.append(
                    SuspectFinding(
                        node=node,
                        category="duplicate_name",
                        severity="medium",
                        reason=f"Duplicate sibling node name '{nm}'",
                        size_bytes=size_bytes,
                    )
                )
            elif nm:
                names.add(nm)

    severity_rank = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: (severity_rank.get(f.severity, 9), f.node.path()))
    return findings


def diffScripts(base_root: Node, target_root: Node) -> ScriptDiffResult:
    """Compare `base_root` (working) against `target_root` (current/broken)."""
    base_map = {n.path(): n for n in base_root.allNodes()}
    target_map = {n.path(): n for n in target_root.allNodes()}

    result = ScriptDiffResult()

    for path, node in target_map.items():
        if path not in base_map:
            result.added.add(path)
            continue

        base_node = base_map[path]
        diffs: List[str] = []
        if base_node.Class() != node.Class():
            diffs.append(f"Class: {base_node.Class()} -> {node.Class()}")

        base_inputs = [x.path() if x else None for x in base_node.inputSlots()]
        target_inputs = [x.path() if x else None for x in node.inputSlots()]
        if base_inputs != target_inputs:
            diffs.append("Inputs changed")

        b_knobs = base_node.editableKnobs()
        t_knobs = node.editableKnobs()
        all_keys = set(b_knobs.keys()) | set(t_knobs.keys())
        changed_knobs = [
            k
            for k in sorted(all_keys)
            if k not in ("xpos", "ypos", "selected") and b_knobs.get(k) != t_knobs.get(k)
        ]
        if changed_knobs:
            diffs.append("Knobs: " + ", ".join(changed_knobs[:6]))

        if diffs:
            result.modified[path] = diffs
        else:
            result.unchanged.add(path)

    for path, node in base_map.items():
        if path not in target_map:
            result.removed.append(node)

    return result


def findExpressionReferences(node: Node, sibling_names: Set[str]) -> List[str]:
    """Return sibling node names referenced via TCL expressions in this node's knobs."""
    refs: List[str] = []
    if not sibling_names:
        return refs

    expr_re = re.compile(r"(?:\[value\s+|parent\.|\b)([A-Za-z_]\w*)\.[A-Za-z_]\w*")
    self_name = node.name()
    for key, val in node.editableKnobs().items():
        if key in ("name", "label", "file", "proxy"):
            continue
        if isinstance(val, str) and ("." in val or "[" in val):
            for match in expr_re.finditer(val):
                target = match.group(1)
                if target != self_name and target in sibling_names and target not in refs:
                    refs.append(target)
    return refs
