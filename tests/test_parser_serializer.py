from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "nk_parser"))

from nuke_parser import (
    Node,
    createNode,
    parseNk,
    parseNkString,
    saveNk,
    serializeNk,
    wouldCreateCycle,
)

TEST_SCENES = REPO_ROOT / "test_scenes"


def test_roundtrip_test_scenes() -> None:
    for nk_file in sorted(TEST_SCENES.glob("*.nk")):
        root = parseNk(str(nk_file))
        serialized = serializeNk(root)
        reparsed = parseNkString(serialized)

        orig_nodes = [
            (n.path(), n.Class(), [x.name() if x else None for x in n.inputSlots()])
            for n in root.allNodes()
        ]
        new_nodes = [
            (n.path(), n.Class(), [x.name() if x else None for x in n.inputSlots()])
            for n in reparsed.allNodes()
        ]
        assert new_nodes == orig_nodes, f"Roundtrip mismatch in {nk_file.name}"
        assert root.preamble_lines == reparsed.preamble_lines


def test_preserves_binary_blobs_and_multiple_user_knobs() -> None:
    hex_blob = "0123456789abcdef;" * 10
    script = f"""version 14.0 v6
Root {{
 inputs 0
 name /tmp/test.nk
 addUserKnob {{20 User}}
 addUserKnob {{7 my_slider}}
}}
OFXuk.co.thefoundry.opticalflares_v1 {{
 inputs 0
 name OpticalFlares1
 xpos 10
 ypos 20
 {hex_blob}
}}
"""
    root = parseNkString(script)
    root.allNodes()[0].setXpos(120)
    out = serializeNk(root)

    assert "addUserKnob {20 User}" in out
    assert "addUserKnob {7 my_slider}" in out
    assert hex_blob in out
    assert "xpos 120" in out


def test_input_slots_and_optional_mask() -> None:
    script = """version 14.0 v6
Root {
 inputs 0
}
Read {
 inputs 0
 name Read1
 xpos 0
 ypos 0
}
set N0 [stack 0]
push 0
push $N0
Merge2 {
 inputs 2+1
 name Merge1
 xpos 0
 ypos 100
}
"""
    root = parseNkString(script)
    merge = [n for n in root.allNodes() if n.name() == "Merge1"][0]
    assert merge.inputCount() == 3
    assert [x.name() if x else None for x in merge.inputSlots()] == [
        "Read1",
        None,
        "Read1",
    ]

    out = serializeNk(root)
    assert "inputs 2+1" in out
    reparsed = parseNkString(out)
    merge2 = [n for n in reparsed.allNodes() if n.name() == "Merge1"][0]
    assert [x.name() if x else None for x in merge2.inputSlots()] == [
        "Read1",
        None,
        "Read1",
    ]


def test_graph_mutations_and_cycle_prevention(tmp_path: Path) -> None:
    root = Node("Root", {"inputs": 0, "name": "test.nk"})
    read = createNode("Read", parent=root, xpos=0, ypos=0)
    blur = createNode("Blur", parent=root, xpos=0, ypos=100)
    grade = createNode("Grade", parent=root, xpos=0, ypos=200)

    blur.setInput(0, read)
    grade.setInput(0, blur)

    assert wouldCreateCycle(grade, read) is True
    assert wouldCreateCycle(read, grade) is False

    # Remove Blur and bridge Read -> Grade.
    root.removeChild(blur)
    grade.setInput(0, read)

    out_path = tmp_path / "edited.nk"
    saveNk(root, str(out_path), create_backup=True)
    assert out_path.exists()

    # Overwrite with backup.
    grade.setDisable(True)
    saveNk(root, str(out_path), create_backup=True)
    assert (tmp_path / "edited.nk.bak").exists()

    reloaded = parseNk(str(out_path))
    reloaded_grade = [n for n in reloaded.allNodes() if n.name() == "Grade1"][0]
    assert reloaded_grade.disable() is True
    assert reloaded_grade.input(0).name() == "Read1"


def test_clone_source_promotion() -> None:
    script = """version 14.0 v6
Root {
 inputs 0
}
Grade {
 inputs 0
 name Grade1
 xpos 0
 ypos 0
}
set C0 [stack 0]
clone $C0 {
 xpos 100
 ypos 0
}
"""
    root = parseNkString(script)
    children = list(root.children())
    assert len(children) == 2
    orig, cloned = children
    assert cloned.isClone()

    root.removeChild(orig)
    assert len(root.children()) == 1
    assert cloned._source_node is None

    out = serializeNk(root)
    reparsed = parseNkString(out)
    assert len(reparsed.children()) == 1
    assert reparsed.children()[0].name() == "Grade1"
