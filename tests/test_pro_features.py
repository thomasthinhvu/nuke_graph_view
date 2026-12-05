from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "nk_parser"))
sys.path.insert(0, str(REPO_ROOT / "nkview"))

from nkview.app import NkViewMainWindow
from nkview.commands import SpliceNodeOnWireCommand, SwapInputsCommand
from nkview.qt import QtWidgets
from nuke_parser import (
    createNode,
    diffScripts,
    findExpressionReferences,
    parseNk,
    parseNkString,
    scanScript,
    serializeSelection,
)
from nuke_parser.cli import runHeadlessCli


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def test_script_doctor_and_diff() -> None:
    base_nk = """version 14.0 v6
Root {
 inputs 0
}
Read {
 inputs 0
 file Z:/shows/ep01/plate.####.exr
 name Read1
 xpos 0
 ypos 0
}
Grade {
 name Grade1
 xpos 0
 ypos 100
}
"""
    broken_nk = """version 14.0 v6
Root {
 inputs 0
}
Read {
 inputs 0
 file Z:/shows/ep01/plate.####.exr
 name Read1
 xpos 0
 ypos 0
}
Grade {
 mix "[value Read1.origfirst]"
 name Grade1
 xpos 0
 ypos 100
}
OFXuk.co.thefoundry.opticalflares_v1 {
 inputs 1
 name OpticalFlares1
 xpos 900000
 ypos 100
}
"""
    base_root = parseNkString(base_nk)
    broken_root = parseNkString(broken_nk)

    findings = scanScript(broken_root)
    categories = {f.category for f in findings}
    assert "ofx_plugin" in categories
    assert "broken_coords" in categories

    diff = diffScripts(base_root, broken_root)
    assert "/Root/OpticalFlares1" in diff.added
    assert "/Root/Grade1" in diff.modified

    grade = [n for n in broken_root.allNodes() if n.name() == "Grade1"][0]
    refs = findExpressionReferences(grade, {"Read1", "Grade1", "OpticalFlares1"})
    assert refs == ["Read1"]


def test_nuke_two_way_clipboard() -> None:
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
Blur {
 size 5
 name Blur1
 xpos 0
 ypos 80
}
"""
    root = parseNkString(script)
    nodes = list(root.children())
    clip_text = serializeSelection(nodes)
    assert "set cut_paste_input [stack 0]" in clip_text
    assert "Root {" not in clip_text

    pasted_root = parseNkString(clip_text)
    assert [n.name() for n in pasted_root.children()] == ["Read1", "Blur1"]
    assert pasted_root.children()[1].input(0).name() == "Read1"


def test_headless_cli(tmp_path: Path) -> None:
    src = tmp_path / "shot.nk"
    out = tmp_path / "shot_fixed.nk"
    src.write_text(
        """version 14.0 v6
Root {
 inputs 0
}
Read {
 inputs 0
 file Z:/shows/s01/a.exr
 name Read1
 xpos 0
 ypos 0
}
OFXcom.plugin_v1 {
 inputs 1
 name BadOFX
 xpos 0
 ypos 100
}
Viewer {
 inputs 1
 name Viewer1
 xpos 0
 ypos 200
}
""",
        encoding="utf-8",
    )

    rc = runHeadlessCli(
        str(src),
        doctor=True,
        check=True,
        disable_patterns=["OFX*"],
        disable_viewers=True,
        remap_pairs=[("Z:/shows/", "/mnt/shows/")],
        out_path=str(out),
    )
    assert rc == 0
    assert out.exists()

    reloaded = parseNk(str(out))
    by_name = {n.name(): n for n in reloaded.allNodes()}
    assert by_name["BadOFX"].disable() is True
    assert by_name["Viewer1"].disable() is True
    assert by_name["Read1"].knob("file") == "/mnt/shows/s01/a.exr"


def test_multitab_and_pro_dag_commands(qapp) -> None:
    win = NkViewMainWindow()
    win.loadNk(str(REPO_ROOT / "test_scenes" / "nested_group.nk"))
    win.loadNk(str(REPO_ROOT / "test_scenes" / "fix_node_class_matching.nk"), new_tab=True)
    assert win.tabCount() >= 2

    graph = win._node_graph_view
    root = graph.rootNode()
    assert root is not None

    # Test SwapInputsCommand & SpliceNodeOnWireCommand
    read1 = createNode("Read", name="R_A", parent=root, xpos=0, ypos=0)
    read2 = createNode("Read", name="R_B", parent=root, xpos=120, ypos=0)
    merge = createNode("Merge2", name="M_Test", parent=root, xpos=60, ypos=100)
    merge.setInput(0, read1)
    merge.setInput(1, read2)
    graph.onNodesBulkChanged(root)

    graph.undoStack().push(SwapInputsCommand(graph, [merge]))
    assert merge.input(0) is read2 and merge.input(1) is read1

    blur = createNode("Blur", name="SpliceBlur", parent=root, xpos=0, ypos=50)
    graph.onNodeAdded(root, blur)
    graph.undoStack().push(SpliceNodeOnWireCommand(graph, blur, read2, merge, 0))
    assert blur.input(0) is read2 and merge.input(0) is blur

    # Test QuickFindBar, Backdrop wrap, Auto-layout, Script Doctor & Asset panels
    graph.selectNodeObjects([read1, read2])
    graph.wrapSelectedInBackdrop()
    assert any(n.Class() == "BackdropNode" for n in root.children())

    graph.selectNodeObjects([read1, read2, merge])
    graph.autoLayoutSelected()

    win.doctor_panel.scanCurrent()
    win.asset_panel.refresh()
    for g in list(win._tabs_state.keys()):
        g.undoStack().setClean()
    win.close()
