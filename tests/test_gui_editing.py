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
from nkview.commands import (
    AddNodeCommand,
    ConnectCommand,
    DeleteNodesCommand,
    DisconnectCommand,
    EditKnobCommand,
    MoveNodesCommand,
    RenameNodeCommand,
    ToggleDisableCommand,
)
from nkview.qt import QtCore, QtWidgets
from nuke_parser import createNode, parseNk


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def test_load_and_edit_roundtrip(qapp, tmp_path: Path) -> None:
    win = NkViewMainWindow()
    nk_path = REPO_ROOT / "test_scenes" / "nested_group.nk"
    win.loadNk(str(nk_path))

    graph = win._node_graph_view
    root = graph.rootNode()
    assert root is not None
    initial_count = len(root.children())

    stack = graph.undoStack()

    # 1. Add a Blur node.
    blur = createNode("Blur", name="TestBlur1", xpos=100, ypos=100)
    stack.push(AddNodeCommand(graph, root, blur))
    assert len(root.children()) == initial_count + 1

    # 2. Move node.
    stack.push(MoveNodesCommand(graph, [(blur, (100, 100), (250, 320))]))
    assert (blur.xpos(), blur.ypos()) == (250, 320)

    # 3. Connect Grade1 -> TestBlur1.
    grade1 = [n for n in root.children() if n.name() == "Grade1"][0]
    stack.push(ConnectCommand(graph, grade1, blur, 0))
    assert blur.input(0) is grade1

    # 4. Toggle disable + Edit knob + Rename.
    stack.push(ToggleDisableCommand(graph, [blur]))
    assert blur.disable() is True

    stack.push(EditKnobCommand(graph, blur, "size", 12.5))
    assert blur.knob("size") == 12.5

    stack.push(RenameNodeCommand(graph, blur, "RenamedBlur"))
    assert blur.name() == "RenamedBlur"

    # 5. Undo and Redo verification.
    stack.undo()  # undo rename
    assert blur.name() == "TestBlur1"
    stack.redo()
    assert blur.name() == "RenamedBlur"

    # 6. Disconnect and Delete with bridge.
    dot = createNode("Dot", name="MidDot", xpos=250, ypos=400)
    stack.push(AddNodeCommand(graph, root, dot, connect_from=blur, connect_slot=0))
    assert dot.input(0) is blur

    stack.push(DeleteNodesCommand(graph, root, [blur], bridge=True))
    assert dot.input(0) is grade1

    stack.undo()  # restore blur
    assert dot.input(0) is blur

    # 7. Save to temp file and reload into a fresh window.
    out_file = tmp_path / "saved_scene.nk"
    win._current_file = str(out_file)
    assert win.saveNk() is True
    assert out_file.exists()

    reloaded = parseNk(str(out_file))
    names = {n.name() for n in reloaded.children()}
    assert "RenamedBlur" in names
    assert "MidDot" in names

    win.close()


def test_outliner_safe_regex_search(qapp) -> None:
    win = NkViewMainWindow()
    win.loadNk(str(REPO_ROOT / "test_scenes" / "fix_node_class_matching.nk"))
    # Should not raise re.error on unbalanced brackets/parens.
    win.outliner._search_lineedit.setText("([unclosed")
    assert win.outliner._view.filter_model.filter is not None
    win.outliner._search_lineedit.setText("")
    win.close()
