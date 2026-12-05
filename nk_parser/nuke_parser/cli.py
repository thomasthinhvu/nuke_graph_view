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

import fnmatch
import json
from typing import List, Optional, Tuple

from nuke_parser.doctor import diffScripts, scanScript
from nuke_parser.parser import parseNk, parseNkString
from nuke_parser.serializer import saveNk, serializeNk


def runHeadlessCli(
    file_path: str,
    doctor: bool = False,
    check: bool = False,
    disable_patterns: Optional[List[str]] = None,
    disable_viewers: bool = False,
    remap_pairs: Optional[List[Tuple[str, str]]] = None,
    diff_with: Optional[str] = None,
    out_path: Optional[str] = None,
    json_output: bool = False,
) -> int:
    """Execute headless .nk inspection, repair, or path remapping without Qt UI."""
    root = parseNk(file_path)

    if check:
        serialized = serializeNk(root)
        reparsed = parseNkString(serialized)
        orig_count = len(root.allNodes())
        new_count = len(reparsed.allNodes())
        if orig_count != new_count:
            print(f"CHECK FAILED: node count mismatch ({orig_count} vs {new_count})")
            return 2
        print(f"CHECK OK: {file_path} ({orig_count} nodes, round-trip valid)")

    if doctor:
        findings = scanScript(root)
        if json_output:
            payload = [
                {
                    "path": f.node.path(),
                    "class": f.node.Class(),
                    "category": f.category,
                    "severity": f.severity,
                    "reason": f.reason,
                    "size_bytes": f.size_bytes,
                }
                for f in findings
            ]
            print(json.dumps(payload, indent=2))
        else:
            if not findings:
                print(f"DOCTOR OK: No crash suspects found in {file_path}")
            else:
                print(f"DOCTOR FOUND {len(findings)} SUSPECT(S) in {file_path}:")
                for f in findings:
                    print(
                        f"  [{f.severity.upper()}] {f.node.path()} ({f.node.Class()}) - {f.reason}"
                    )

    if diff_with:
        base_root = parseNk(diff_with)
        diff = diffScripts(base_root, root)
        print(
            f"DIFF ({diff_with} -> {file_path}): "
            f"+{len(diff.added)} added, -{len(diff.removed)} removed, "
            f"~{len(diff.modified)} modified"
        )
        for p in sorted(diff.added):
            print(f"  + {p}")
        for n in diff.removed:
            print(f"  - {n.path()} ({n.Class()})")
        for p, msgs in sorted(diff.modified.items()):
            print(f"  ~ {p}: {'; '.join(msgs)}")

    modified = False

    if disable_patterns:
        for node in root.allNodes():
            if any(
                fnmatch.fnmatchcase(node.Class(), pat)
                or fnmatch.fnmatchcase(node.name(), pat)
                for pat in disable_patterns
            ):
                node.setDisable(True)
                modified = True

    if disable_viewers:
        for node in root.allNodes():
            if node.Class() in ("Viewer", "Write", "DeepWrite"):
                node.setDisable(True)
                modified = True

    if remap_pairs:
        for node in root.allNodes():
            for knob_name in ("file", "proxy", "vfield_file"):
                val = node.knob(knob_name)
                if isinstance(val, str) and val:
                    new_val = val
                    for old_prefix, new_prefix in remap_pairs:
                        if old_prefix in new_val:
                            new_val = new_val.replace(old_prefix, new_prefix)
                    if new_val != val:
                        node.setKnob(knob_name, new_val)
                        modified = True

    if modified:
        target = out_path or file_path
        saveNk(root, target, create_backup=(target == file_path))
        print(f"SAVED: {target}")

    return 0
