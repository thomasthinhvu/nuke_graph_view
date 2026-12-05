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

import argparse
import ctypes
from dataclasses import dataclass
import functools
import os
import platform
import sys
from typing import Dict, Optional

import nkview
from nkview import utils
from nkview.asset_panel import AssetManagerPanel
from nkview.constants import QT_STYLE
from nkview.doctor_panel import ScriptDoctorPanel
from nkview.graph_view import NukeNodeGraphWidget
from nkview.icons import appIcon
from nkview.outliner import OutlinerWidget
from nkview.properties_panel import PropertiesPanel
from nkview.qt import QtCore, QtGui, QtWidgets, enable_high_dpi
from nuke_parser.cli import runHeadlessCli
from nuke_parser.parser import _parseGizmos
from nuke_parser.serializer import saveNk


def _setupCli() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="NkView - Cross-platform standalone Nuke (.nk) viewer, editor & script doctor."
    )
    parser.add_argument("--open", "-o", help="File path to .nk or .gizmo file")
    parser.add_argument(
        "--portable",
        action="store_true",
        help="Store settings locally in ./portable_data instead of OS user profile",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Headless: scan .nk script for crash suspects and exit",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Headless: verify .nk parse & round-trip integrity and exit",
    )
    parser.add_argument(
        "--disable-class",
        action="append",
        default=[],
        help="Headless: disable nodes matching class/name pattern (e.g. OFX*)",
    )
    parser.add_argument(
        "--disable-viewers",
        action="store_true",
        help="Headless: disable all Viewer/Write/DeepWrite nodes",
    )
    parser.add_argument(
        "--remap",
        nargs=2,
        action="append",
        metavar=("OLD", "NEW"),
        default=[],
        help="Headless: remap file paths from OLD prefix to NEW prefix",
    )
    parser.add_argument(
        "--diff",
        metavar="BASE_NK",
        help="Headless: diff input .nk against BASE_NK",
    )
    parser.add_argument("--out", help="Headless: output .nk path when modifying")
    parser.add_argument("--json", action="store_true", help="Headless: JSON output")
    parser.add_argument("file", nargs="?", help="Optional positional .nk file to open")
    return parser.parse_args()


@dataclass
class _TabState:
    graph: NukeNodeGraphWidget
    file_path: Optional[str] = None
    backup_done_for: Optional[str] = None


class NkViewMainWindow(QtWidgets.QMainWindow):
    """Multi-tab main application window for viewing, diagnosing, and editing Nuke scripts."""

    def __init__(self):
        super().__init__()
        self._auto_backup: bool = True
        self._tabs_state: Dict[NukeNodeGraphWidget, _TabState] = {}

        self.setWindowTitle("NkView")
        self.setWindowIcon(appIcon())
        self.resize(1600, 880)
        self.setStyleSheet(QT_STYLE)

        self.outliner = OutlinerWidget(self)

        self._tab_widget = QtWidgets.QTabWidget(self)
        self._tab_widget.setTabsClosable(True)
        self._tab_widget.setMovable(True)
        self._tab_widget.tabCloseRequested.connect(self._closeTabIndex)
        self._tab_widget.currentChanged.connect(self._onActiveTabChanged)

        # Right-hand Inspector Tabs: Properties | Script Doctor | Assets
        self._inspector_tabs = QtWidgets.QTabWidget(self)
        self._inspector_tabs.setMinimumWidth(310)
        self.properties_panel = PropertiesPanel(self)
        self.doctor_panel = ScriptDoctorPanel(self)
        self.asset_panel = AssetManagerPanel(self)
        self._inspector_tabs.addTab(self.properties_panel, "Properties")
        self._inspector_tabs.addTab(self.doctor_panel, "Script Doctor")
        self._inspector_tabs.addTab(self.asset_panel, "Assets")

        splitter = QtWidgets.QSplitter(self)
        splitter.addWidget(self.outliner)
        splitter.addWidget(self._tab_widget)
        splitter.addWidget(self._inspector_tabs)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 5)
        splitter.setStretchFactor(2, 2)
        self.setCentralWidget(splitter)

        self._undo_group = QtGui.QUndoGroup(self)
        self._undo_group.cleanChanged.connect(lambda _c: self._updateWindowTitle())

        self._setupMenu()
        self._setupToolbar()
        self.statusBar().showMessage(
            "Ready — Tab: Add Node | Ctrl+F: Find | Alt+B: Backdrop | L: Layout | Shift+X: Swap"
        )

        self.outliner.nodesSelected.connect(
            lambda paths: self._node_graph_view.selectNodes(paths)
        )
        self.outliner.nodesDeSelected.connect(
            lambda paths: self._node_graph_view.deselectNodes(paths)
        )
        self.outliner.navigated.connect(
            lambda path: self._node_graph_view.navigateToNode(path)
        )
        self.outliner.deleteRequested.connect(
            lambda: self._node_graph_view.deleteSelected(bridge=True)
        )
        self.outliner.disableRequested.connect(
            lambda: self._node_graph_view.toggleDisableSelected()
        )

        self.newTab()

    @property
    def _node_graph_view(self) -> NukeNodeGraphWidget:
        w = self._tab_widget.currentWidget()
        if isinstance(w, NukeNodeGraphWidget):
            return w
        return self.newTab()

    @property
    def _current_file(self) -> Optional[str]:
        st = self._tabs_state.get(self._node_graph_view)
        return st.file_path if st else None

    @_current_file.setter
    def _current_file(self, value: Optional[str]) -> None:
        st = self._tabs_state.get(self._node_graph_view)
        if st:
            st.file_path = value

    def tabCount(self) -> int:
        return self._tab_widget.count()

    def newTab(self, switch_to: bool = True) -> NukeNodeGraphWidget:
        graph = NukeNodeGraphWidget(self)
        state = _TabState(graph=graph)
        self._tabs_state[graph] = state
        self._undo_group.addStack(graph.undoStack())

        graph.sceneLoaded.connect(lambda node, g=graph: self._onSceneLoaded(g, node))
        graph.scenePath.connect(lambda p, g=graph: self._onScenePath(g, p))
        graph.loadRequested.connect(self.loadNk)
        graph.graphModified.connect(
            lambda rebuild, g=graph: self._onGraphModified(g, rebuild)
        )
        graph.statusMessage.connect(lambda msg: self.statusBar().showMessage(msg, 4000))
        graph.selectionChanged.connect(
            lambda paths, g=graph: self._onSelectionChanged(g, paths)
        )
        graph.undoStack().cleanChanged.connect(
            lambda _clean, g=graph: self._updateTabTitle(g)
        )

        idx = self._tab_widget.addTab(graph, "Untitled.nk")
        if switch_to:
            self._tab_widget.setCurrentIndex(idx)
        graph.newScene()
        return graph

    def _onActiveTabChanged(self, _index: int) -> None:
        graph = self._tab_widget.currentWidget()
        if not isinstance(graph, NukeNodeGraphWidget):
            return
        self._undo_group.setActiveStack(graph.undoStack())
        state = self._tabs_state.get(graph)
        root = graph.rootNode()
        self.outliner.buildTree(root)
        self.outliner.selectNodes([n.path() for n in graph.selectedNodes()])
        self.properties_panel.bindGraph(graph)
        selected = graph.selectedNodes()
        self.properties_panel.setNode(selected[0] if selected else None, root)
        self.doctor_panel.bindGraph(graph, state.file_path if state else None)
        self.asset_panel.bindGraph(graph)
        self._updateWindowTitle()

    def _onSceneLoaded(self, graph: NukeNodeGraphWidget, node) -> None:
        if graph is self._tab_widget.currentWidget():
            nk_root = node.nk_node if node is not None else None
            self.outliner.buildTree(nk_root)
            self.properties_panel.bindGraph(graph)
            self.properties_panel.setNode(None, nk_root)
            state = self._tabs_state.get(graph)
            self.doctor_panel.bindGraph(graph, state.file_path if state else None)
            self.asset_panel.bindGraph(graph)
        self._updateTabTitle(graph)
        self._updateWindowTitle()

    def _onScenePath(self, graph: NukeNodeGraphWidget, file_path: str) -> None:
        st = self._tabs_state.get(graph)
        if st:
            st.file_path = os.path.abspath(file_path)
            st.backup_done_for = None
        self._updateTabTitle(graph)
        self._updateWindowTitle()
        self._updateRecentlyOpenedCallback(file_path)

    def _onGraphModified(self, graph: NukeNodeGraphWidget, rebuild_outliner: bool) -> None:
        if graph is self._tab_widget.currentWidget():
            if rebuild_outliner:
                self.outliner.buildTree(graph.rootNode())
                self.outliner.selectNodes([n.path() for n in graph.selectedNodes()])
            self.properties_panel.refresh()
            self.asset_panel.refresh()
        self._updateTabTitle(graph)
        self._updateWindowTitle()

    def _onSelectionChanged(self, graph: NukeNodeGraphWidget, paths) -> None:
        if graph is not self._tab_widget.currentWidget():
            return
        self.outliner.selectNodes(paths)
        selected = graph.selectedNodes()
        self.properties_panel.setNode(
            selected[0] if selected else None,
            graph.rootNode(),
        )

    def _updateTabTitle(self, graph: NukeNodeGraphWidget) -> None:
        idx = self._tab_widget.indexOf(graph)
        if idx < 0:
            return
        st = self._tabs_state.get(graph)
        name = os.path.basename(st.file_path) if st and st.file_path else "Untitled.nk"
        dirty = "*" if not graph.undoStack().isClean() else ""
        self._tab_widget.setTabText(idx, f"{name}{dirty}")

    def _updateWindowTitle(self) -> None:
        graph = self._tab_widget.currentWidget()
        if not isinstance(graph, NukeNodeGraphWidget):
            self.setWindowTitle("NkView")
            return
        st = self._tabs_state.get(graph)
        base = st.file_path if st and st.file_path else "Untitled.nk"
        dirty = "*" if not graph.undoStack().isClean() else ""
        portable_tag = " [Portable]" if utils.isPortableMode() else ""
        self.setWindowTitle(f"NkView{portable_tag} - {base}{dirty}")

    def _confirmDiscardGraph(self, graph: NukeNodeGraphWidget) -> bool:
        if graph.undoStack().isClean():
            return True
        st = self._tabs_state.get(graph)
        label = os.path.basename(st.file_path) if st and st.file_path else "Untitled.nk"
        reply = QtWidgets.QMessageBox.question(
            self,
            "Unsaved Changes",
            f"Save changes to '{label}' before closing?",
            QtWidgets.QMessageBox.Save
            | QtWidgets.QMessageBox.Discard
            | QtWidgets.QMessageBox.Cancel,
            QtWidgets.QMessageBox.Save,
        )
        if reply == QtWidgets.QMessageBox.Save:
            return self._saveGraph(graph)
        return reply == QtWidgets.QMessageBox.Discard

    def _closeTabIndex(self, index: int) -> None:
        graph = self._tab_widget.widget(index)
        if not isinstance(graph, NukeNodeGraphWidget):
            return
        if not self._confirmDiscardGraph(graph):
            return
        self._undo_group.removeStack(graph.undoStack())
        self._tabs_state.pop(graph, None)
        self._tab_widget.removeTab(index)
        graph.deleteLater()
        if self._tab_widget.count() == 0:
            self.newTab()

    def newNk(self) -> None:
        self.newTab(switch_to=True)

    def loadNk(self, file_path: str, new_tab: bool = False) -> None:
        if not os.path.exists(file_path):
            QtWidgets.QMessageBox.warning(
                self, "File Not Found", f"File does not exist:\n{file_path}"
            )
            return
        abs_target = os.path.abspath(file_path)
        # Focus existing tab if already open.
        for i in range(self._tab_widget.count()):
            g = self._tab_widget.widget(i)
            st = self._tabs_state.get(g)
            if st and st.file_path == abs_target:
                self._tab_widget.setCurrentIndex(i)
                return

        cur = self._node_graph_view
        cur_state = self._tabs_state.get(cur)
        is_empty_untitled = (
            cur_state is not None
            and cur_state.file_path is None
            and cur.undoStack().isClean()
            and cur.rootNode() is not None
            and len(cur.rootNode().children()) == 0
        )
        if new_tab or not is_empty_untitled:
            cur = self.newTab(switch_to=True)
        cur.loadNk(abs_target)

    def _saveGraph(self, graph: NukeNodeGraphWidget) -> bool:
        st = self._tabs_state.get(graph)
        if st is None:
            return False
        if not st.file_path:
            return self._saveGraphAs(graph)
        root = graph.rootNode()
        if root is None:
            return False
        create_bak = self._auto_backup and st.backup_done_for != st.file_path
        try:
            saveNk(root, st.file_path, create_backup=create_bak)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(
                self, "Save Error", f"Could not save file:\n{exc}"
            )
            return False
        if create_bak:
            st.backup_done_for = st.file_path
        graph.undoStack().setClean()
        self._updateTabTitle(graph)
        self._updateWindowTitle()
        self.statusBar().showMessage(f"Saved: {st.file_path}", 4000)
        return True

    def _saveGraphAs(self, graph: NukeNodeGraphWidget) -> bool:
        st = self._tabs_state.get(graph)
        root = graph.rootNode()
        if st is None or root is None:
            return False
        start_dir = (
            os.path.dirname(st.file_path) if st.file_path else QtCore.QDir.currentPath()
        )
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Save Nuke Script As...",
            start_dir,
            "Nuke Script (*.nk);;Gizmo (*.gizmo)",
        )
        if not path:
            return False
        st.file_path = os.path.abspath(path)
        st.backup_done_for = None
        return self._saveGraph(graph)

    def saveNk(self) -> bool:
        return self._saveGraph(self._node_graph_view)

    def saveNkAs(self) -> bool:
        return self._saveGraphAs(self._node_graph_view)

    def _reloadNkCallback(self) -> None:
        st = self._tabs_state.get(self._node_graph_view)
        if st and st.file_path and self._confirmDiscardGraph(self._node_graph_view):
            self._node_graph_view.loadNk(st.file_path)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        for i in range(self._tab_widget.count()):
            g = self._tab_widget.widget(i)
            if isinstance(g, NukeNodeGraphWidget) and not self._confirmDiscardGraph(g):
                event.ignore()
                return
        event.accept()

    def _setupMenu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        new_action = QtWidgets.QAction("New Tab / Script", self)
        new_action.setShortcut(QtGui.QKeySequence.New)
        new_action.triggered.connect(self.newNk)
        file_menu.addAction(new_action)

        open_action = QtWidgets.QAction("Open...", self)
        open_action.setShortcut(QtGui.QKeySequence.Open)
        open_action.triggered.connect(self._openNkFileCallback)
        file_menu.addAction(open_action)

        self.open_recent = file_menu.addMenu("Open Recent")
        self._buildRecentlyOpenedMenu()

        file_menu.addSeparator()

        save_action = QtWidgets.QAction("Save", self)
        save_action.setShortcut(QtGui.QKeySequence.Save)
        save_action.triggered.connect(self.saveNk)
        file_menu.addAction(save_action)

        save_as_action = QtWidgets.QAction("Save As...", self)
        save_as_action.setShortcut(QtGui.QKeySequence.SaveAs)
        save_as_action.triggered.connect(self.saveNkAs)
        file_menu.addAction(save_as_action)

        reload_action = QtWidgets.QAction("Reload from Disk", self)
        reload_action.triggered.connect(self._reloadNkCallback)
        file_menu.addAction(reload_action)

        self._backup_action = QtWidgets.QAction("Auto-backup (.bak) on Save", self)
        self._backup_action.setCheckable(True)
        self._backup_action.setChecked(self._auto_backup)
        self._backup_action.toggled.connect(
            lambda checked: setattr(self, "_auto_backup", checked)
        )
        file_menu.addAction(self._backup_action)

        file_menu.addSeparator()
        close_action = QtWidgets.QAction("Quit", self)
        close_action.setShortcut(QtGui.QKeySequence.Quit)
        close_action.triggered.connect(self.close)
        file_menu.addAction(close_action)

        # Edit Menu
        edit_menu = self.menuBar().addMenu("&Edit")

        undo_act = self._undo_group.createUndoAction(self, "Undo")
        undo_act.setShortcut(QtGui.QKeySequence.Undo)
        edit_menu.addAction(undo_act)

        redo_act = self._undo_group.createRedoAction(self, "Redo")
        redo_act.setShortcuts([QtGui.QKeySequence.Redo, QtGui.QKeySequence("Ctrl+Shift+Z")])
        edit_menu.addAction(redo_act)

        edit_menu.addSeparator()

        find_act = QtWidgets.QAction("Find Node / Knob...", self)
        find_act.setShortcut(QtGui.QKeySequence.Find)
        find_act.triggered.connect(lambda: self._node_graph_view.openQuickFind())
        edit_menu.addAction(find_act)

        copy_act = QtWidgets.QAction("Copy (Nuke Clipboard)", self)
        copy_act.setShortcut(QtGui.QKeySequence.Copy)
        copy_act.triggered.connect(lambda: self._node_graph_view.copySelected())
        edit_menu.addAction(copy_act)

        paste_act = QtWidgets.QAction("Paste", self)
        paste_act.setShortcut(QtGui.QKeySequence.Paste)
        paste_act.triggered.connect(lambda: self._node_graph_view.pasteAtScenePos(None))
        edit_menu.addAction(paste_act)

        dup_act = QtWidgets.QAction("Duplicate", self)
        dup_act.setShortcut(QtGui.QKeySequence("Ctrl+D"))
        dup_act.triggered.connect(lambda: self._node_graph_view.duplicateSelected())
        edit_menu.addAction(dup_act)

        sel_all_act = QtWidgets.QAction("Select All", self)
        sel_all_act.setShortcut(QtGui.QKeySequence.SelectAll)
        sel_all_act.triggered.connect(lambda: self._node_graph_view.selectAll())
        edit_menu.addAction(sel_all_act)

        edit_menu.addSeparator()

        add_node_act = QtWidgets.QAction("Add Node... (Tab)", self)
        add_node_act.triggered.connect(
            lambda: self._node_graph_view._view._openTabCreator(
                self._node_graph_view._view.viewport().rect().center()
            )
        )
        edit_menu.addAction(add_node_act)

        wrap_bd_act = QtWidgets.QAction("Wrap Selected in Backdrop (Alt+B)", self)
        wrap_bd_act.triggered.connect(
            lambda: self._node_graph_view.wrapSelectedInBackdrop()
        )
        edit_menu.addAction(wrap_bd_act)

        layout_act = QtWidgets.QAction("Auto-Layout Selected (L)", self)
        layout_act.triggered.connect(lambda: self._node_graph_view.autoLayoutSelected())
        edit_menu.addAction(layout_act)

        swap_act = QtWidgets.QAction("Swap Inputs A/B (Shift+X)", self)
        swap_act.triggered.connect(lambda: self._node_graph_view.swapSelectedInputs())
        edit_menu.addAction(swap_act)

        disable_act = QtWidgets.QAction("Toggle Disable (D)", self)
        disable_act.triggered.connect(lambda: self._node_graph_view.toggleDisableSelected())
        edit_menu.addAction(disable_act)

        conn_act = QtWidgets.QAction("Connect Selected (Y)", self)
        conn_act.triggered.connect(lambda: self._node_graph_view.connectSelectedNodes())
        edit_menu.addAction(conn_act)

        disc_act = QtWidgets.QAction("Disconnect Inputs (Shift+Y)", self)
        disc_act.triggered.connect(lambda: self._node_graph_view.disconnectSelectedNodes())
        edit_menu.addAction(disc_act)

        del_bridge_act = QtWidgets.QAction("Delete (Bridge Pipe) (Del)", self)
        del_bridge_act.triggered.connect(
            lambda: self._node_graph_view.deleteSelected(bridge=True)
        )
        edit_menu.addAction(del_bridge_act)

        del_disc_act = QtWidgets.QAction("Delete (Disconnect) (Shift+Del)", self)
        del_disc_act.triggered.connect(
            lambda: self._node_graph_view.deleteSelected(bridge=False)
        )
        edit_menu.addAction(del_disc_act)

        # View Menu
        view_menu = self.menuBar().addMenu("&View")

        frame_act = QtWidgets.QAction("Frame Selected / All (F)", self)
        frame_act.triggered.connect(lambda: self._node_graph_view.frameSelected())
        view_menu.addAction(frame_act)

        zin_act = QtWidgets.QAction("Zoom In", self)
        zin_act.setShortcut(QtGui.QKeySequence.ZoomIn)
        zin_act.triggered.connect(lambda: self._node_graph_view.zoomIn())
        view_menu.addAction(zin_act)

        zout_act = QtWidgets.QAction("Zoom Out", self)
        zout_act.setShortcut(QtGui.QKeySequence.ZoomOut)
        zout_act.triggered.connect(lambda: self._node_graph_view.zoomOut())
        view_menu.addAction(zout_act)

        zreset_act = QtWidgets.QAction("Reset Zoom", self)
        zreset_act.setShortcut(QtGui.QKeySequence("Ctrl+0"))
        zreset_act.triggered.connect(lambda: self._node_graph_view.resetZoom())
        view_menu.addAction(zreset_act)

        view_menu.addSeparator()

        grid_act = QtWidgets.QAction("Show Grid", self)
        grid_act.setCheckable(True)
        grid_act.setChecked(True)
        grid_act.toggled.connect(lambda c: self._node_graph_view.toggleGrid(c))
        view_menu.addAction(grid_act)

        snap_act = QtWidgets.QAction("Snap to Grid (G)", self)
        snap_act.triggered.connect(lambda: self._node_graph_view.toggleSnapToGrid())
        view_menu.addAction(snap_act)

        minimap_act = QtWidgets.QAction("Show Minimap (M)", self)
        minimap_act.setCheckable(True)
        minimap_act.setChecked(True)
        minimap_act.toggled.connect(lambda c: self._node_graph_view.toggleMinimap(c))
        view_menu.addAction(minimap_act)

        view_menu.addSeparator()

        toggle_outliner = QtWidgets.QAction("Show Outliner", self)
        toggle_outliner.setCheckable(True)
        toggle_outliner.setChecked(True)
        toggle_outliner.toggled.connect(self.outliner.setVisible)
        view_menu.addAction(toggle_outliner)

        toggle_props = QtWidgets.QAction("Show Inspector Panels", self)
        toggle_props.setCheckable(True)
        toggle_props.setChecked(True)
        toggle_props.toggled.connect(self._inspector_tabs.setVisible)
        view_menu.addAction(toggle_props)

        # Tools Menu
        tools_menu = self.menuBar().addMenu("&Tools")
        doc_scan_act = QtWidgets.QAction("Script Doctor: Scan Crash Suspects", self)
        doc_scan_act.triggered.connect(self._openDoctorAndScan)
        tools_menu.addAction(doc_scan_act)

        diff_act = QtWidgets.QAction("Visual Diff With Another .nk...", self)
        diff_act.triggered.connect(self._openDoctorAndDiff)
        tools_menu.addAction(diff_act)

        asset_act = QtWidgets.QAction("Asset & Path Remapper", self)
        asset_act.triggered.connect(
            lambda: self._inspector_tabs.setCurrentWidget(self.asset_panel)
        )
        tools_menu.addAction(asset_act)

        # Help Menu
        help_menu = self.menuBar().addMenu("&Help")
        docs_action = QtWidgets.QAction("Documentation (GitHub)", self)
        docs_action.triggered.connect(self._openDocsCallback)
        help_menu.addAction(docs_action)

        about_action = QtWidgets.QAction("About NkView", self)
        about_action.triggered.connect(self._showAboutCallback)
        help_menu.addAction(about_action)

    def _openDoctorAndScan(self) -> None:
        self._inspector_tabs.setVisible(True)
        self._inspector_tabs.setCurrentWidget(self.doctor_panel)
        self.doctor_panel.scanCurrent()

    def _openDoctorAndDiff(self) -> None:
        self._inspector_tabs.setVisible(True)
        self._inspector_tabs.setCurrentWidget(self.doctor_panel)
        self.doctor_panel.compareWithFile()

    def _setupToolbar(self) -> None:
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.addAction("New Tab", self.newNk)
        tb.addAction("Open", self._openNkFileCallback)
        tb.addAction("Save", self.saveNk)
        tb.addSeparator()
        tb.addAction(
            "Add Node",
            lambda: self._node_graph_view._view._openTabCreator(
                self._node_graph_view._view.viewport().rect().center()
            ),
        )
        tb.addAction("Connect (Y)", lambda: self._node_graph_view.connectSelectedNodes())
        tb.addAction("Swap (Shift+X)", lambda: self._node_graph_view.swapSelectedInputs())
        tb.addAction("Disable (D)", lambda: self._node_graph_view.toggleDisableSelected())
        tb.addAction("Layout (L)", lambda: self._node_graph_view.autoLayoutSelected())
        tb.addAction("Backdrop", lambda: self._node_graph_view.wrapSelectedInBackdrop())
        tb.addSeparator()
        tb.addAction("Script Doctor", self._openDoctorAndScan)
        tb.addAction("Find (Ctrl+F)", lambda: self._node_graph_view.openQuickFind())
        tb.addAction("Frame (F)", lambda: self._node_graph_view.frameSelected())

    def _openNkFileCallback(self) -> None:
        st = self._tabs_state.get(self._node_graph_view)
        start_dir = (
            os.path.dirname(st.file_path)
            if st and st.file_path
            else QtCore.QDir.currentPath()
        )
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Select .nk or .gizmo file to open...",
            start_dir,
            "Nuke Files (*.nk *.gizmo);;All Files (*)",
        )
        if path:
            self.loadNk(path)

    def _updateRecentlyOpenedCallback(self, file_path: str) -> None:
        utils.addRecentlyOpened(os.path.realpath(file_path))
        self._buildRecentlyOpenedMenu()

    def _buildRecentlyOpenedMenu(self) -> None:
        self.open_recent.clear()
        for path in utils.recentlyOpened():
            action = QtWidgets.QAction(path, self)
            action.triggered.connect(functools.partial(self.loadNk, path))
            self.open_recent.addAction(action)

    def _openDocsCallback(self) -> None:
        QtGui.QDesktopServices.openUrl(
            QtCore.QUrl("https://github.com/thomasthinhvu/nuke_graph_view")
        )

    def _showAboutCallback(self) -> None:
        mode = "Portable Mode" if utils.isPortableMode() else "Standard Mode"
        QtWidgets.QMessageBox.about(
            self,
            "About NkView",
            f"<b>NkView v{nkview.__version__}</b> ({mode})<br>"
            "Cross-platform standalone Nuke (.nk) node graph viewer, editor & script doctor.<br><br>"
            "Supports Windows, macOS, and Linux.<br>"
            "Original project by Max Wiklund; extended by thomasthinhvu.",
        )


def run() -> None:
    """Run NkView application (or headless CLI when --doctor/--check/etc. are passed)."""
    args = _setupCli()
    if args.portable:
        utils.setPortableMode(True)

    target = args.open or args.file
    headless_requested = any(
        [
            args.doctor,
            args.check,
            bool(args.disable_class),
            args.disable_viewers,
            bool(args.remap),
            bool(args.diff),
        ]
    )
    if headless_requested:
        if not target:
            print("Error: Please specify an input .nk file (-o or positional).")
            sys.exit(1)
        code = runHeadlessCli(
            target,
            doctor=args.doctor,
            check=args.check,
            disable_patterns=args.disable_class,
            disable_viewers=args.disable_viewers,
            remap_pairs=[tuple(p) for p in args.remap],
            diff_with=args.diff,
            out_path=args.out,
            json_output=args.json,
        )
        sys.exit(code)

    enable_high_dpi()
    if platform.system() == "Windows":
        try:
            app_id = f"nkview.{nkview.__version__}"
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except Exception:
            pass

    app = QtWidgets.QApplication(sys.argv)
    app.setWindowIcon(appIcon())
    app.setStyle("Fusion")
    win = NkViewMainWindow()

    _parseGizmos()

    if target:
        win.loadNk(target)
    win.show()
    sys.exit(app.exec())
