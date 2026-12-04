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
import functools
import os
import platform
import sys
from typing import Optional

import nkview
from nkview import utils
from nkview.constants import QT_STYLE
from nkview.graph_view import NukeNodeGraphWidget
from nkview.icons import appIcon
from nkview.outliner import OutlinerWidget
from nkview.properties_panel import PropertiesPanel
from nkview.qt import QtCore, QtGui, QtWidgets, enable_high_dpi
from nuke_parser.parser import _parseGizmos
from nuke_parser.serializer import saveNk


def _setupCli() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="NkView - Cross-platform standalone Nuke (.nk) viewer and editor."
    )
    parser.add_argument("--open", "-o", help="File path to .nk or .gizmo file")
    parser.add_argument(
        "--portable",
        action="store_true",
        help="Store settings locally in ./portable_data instead of OS user profile",
    )
    parser.add_argument("file", nargs="?", help="Optional positional .nk file to open")
    return parser.parse_args()


class NkViewMainWindow(QtWidgets.QMainWindow):
    """Main application window for viewing and editing Nuke (.nk) scripts."""

    def __init__(self):
        super().__init__()
        self._current_file: Optional[str] = None
        self._backup_done_for_file: Optional[str] = None
        self._auto_backup: bool = True

        self.setWindowTitle("NkView")
        self.setWindowIcon(appIcon())
        self.resize(1560, 860)
        self.setStyleSheet(QT_STYLE)

        self.outliner = OutlinerWidget(self)
        self._node_graph_view = NukeNodeGraphWidget(self)
        self.properties_panel = PropertiesPanel(self)
        self.properties_panel.bindGraph(self._node_graph_view)

        splitter = QtWidgets.QSplitter(self)
        splitter.addWidget(self.outliner)
        splitter.addWidget(self._node_graph_view)
        splitter.addWidget(self.properties_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 5)
        splitter.setStretchFactor(2, 2)
        self.setCentralWidget(splitter)

        self._setupMenu()
        self._setupToolbar()
        self.statusBar().showMessage("Ready — Tab: Add Node | Drag Ports: Wire | Del: Delete")

        self._node_graph_view.sceneLoaded.connect(self._onSceneLoaded)
        self._node_graph_view.scenePath.connect(self._onScenePath)
        self._node_graph_view.loadRequested.connect(self.loadNk)
        self._node_graph_view.graphModified.connect(self._onGraphModified)
        self._node_graph_view.statusMessage.connect(
            lambda msg: self.statusBar().showMessage(msg, 4000)
        )
        self._node_graph_view.undoStack().cleanChanged.connect(
            lambda _clean: self._updateWindowTitle()
        )

        self.outliner.nodesSelected.connect(self._node_graph_view.selectNodes)
        self.outliner.nodesDeSelected.connect(self._node_graph_view.deselectNodes)
        self.outliner.navigated.connect(self._node_graph_view.navigateToNode)
        self.outliner.deleteRequested.connect(
            lambda: self._node_graph_view.deleteSelected(bridge=True)
        )
        self.outliner.disableRequested.connect(
            self._node_graph_view.toggleDisableSelected
        )

        self._node_graph_view.selectionChanged.connect(self._onSelectionChanged)

    def _onSceneLoaded(self, node) -> None:
        nk_root = node.nk_node if node is not None else None
        self.outliner.buildTree(nk_root)
        self.properties_panel.setNode(None, nk_root)
        self._updateWindowTitle()

    def _onScenePath(self, file_path: str) -> None:
        self._current_file = os.path.abspath(file_path)
        self._backup_done_for_file = None
        self._updateWindowTitle()
        self._updateRecentlyOpenedCallback(file_path)

    def _onGraphModified(self, rebuild_outliner: bool) -> None:
        if rebuild_outliner:
            self.outliner.buildTree(self._node_graph_view.rootNode())
            self.outliner.selectNodes(
                [n.path() for n in self._node_graph_view.selectedNodes()]
            )
        self.properties_panel.refresh()
        self._updateWindowTitle()

    def _onSelectionChanged(self, paths) -> None:
        self.outliner.selectNodes(paths)
        selected = self._node_graph_view.selectedNodes()
        self.properties_panel.setNode(
            selected[0] if selected else None,
            self._node_graph_view.rootNode(),
        )

    def _updateWindowTitle(self) -> None:
        base = self._current_file if self._current_file else "Untitled.nk"
        dirty = "*" if not self._node_graph_view.undoStack().isClean() else ""
        self.setWindowTitle(f"NkView - {base}{dirty}")

    def _confirmDiscardIfDirty(self) -> bool:
        if self._node_graph_view.undoStack().isClean():
            return True
        reply = QtWidgets.QMessageBox.question(
            self,
            "Unsaved Changes",
            "You have unsaved changes. Save before continuing?",
            QtWidgets.QMessageBox.Save
            | QtWidgets.QMessageBox.Discard
            | QtWidgets.QMessageBox.Cancel,
            QtWidgets.QMessageBox.Save,
        )
        if reply == QtWidgets.QMessageBox.Save:
            return self.saveNk()
        return reply == QtWidgets.QMessageBox.Discard

    def newNk(self) -> None:
        if not self._confirmDiscardIfDirty():
            return
        self._current_file = None
        self._backup_done_for_file = None
        self._node_graph_view.newScene()
        self._updateWindowTitle()

    def loadNk(self, file_path: str) -> None:
        if not self._confirmDiscardIfDirty():
            return
        if not os.path.exists(file_path):
            QtWidgets.QMessageBox.warning(
                self, "File Not Found", f"File does not exist:\n{file_path}"
            )
            return
        self._node_graph_view.loadNk(file_path)

    def saveNk(self) -> bool:
        if not self._current_file:
            return self.saveNkAs()
        root = self._node_graph_view.rootNode()
        if root is None:
            return False
        create_bak = (
            self._auto_backup and self._backup_done_for_file != self._current_file
        )
        try:
            saveNk(root, self._current_file, create_backup=create_bak)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(
                self, "Save Error", f"Could not save file:\n{exc}"
            )
            return False
        if create_bak:
            self._backup_done_for_file = self._current_file
        self._node_graph_view.undoStack().setClean()
        self._updateWindowTitle()
        self.statusBar().showMessage(f"Saved: {self._current_file}", 4000)
        return True

    def saveNkAs(self) -> bool:
        root = self._node_graph_view.rootNode()
        if root is None:
            return False
        start_dir = (
            os.path.dirname(self._current_file)
            if self._current_file
            else QtCore.QDir.currentPath()
        )
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Save Nuke Script As...",
            start_dir,
            "Nuke Script (*.nk);;Gizmo (*.gizmo)",
        )
        if not path:
            return False
        self._current_file = os.path.abspath(path)
        self._backup_done_for_file = None
        return self.saveNk()

    def _reloadNkCallback(self) -> None:
        if self._current_file:
            self.loadNk(self._current_file)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._confirmDiscardIfDirty():
            event.accept()
        else:
            event.ignore()

    def _setupMenu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        new_action = QtWidgets.QAction("New Script", self)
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
        undo_stack = self._node_graph_view.undoStack()

        undo_act = undo_stack.createUndoAction(self, "Undo")
        undo_act.setShortcut(QtGui.QKeySequence.Undo)
        edit_menu.addAction(undo_act)

        redo_act = undo_stack.createRedoAction(self, "Redo")
        redo_act.setShortcuts([QtGui.QKeySequence.Redo, QtGui.QKeySequence("Ctrl+Shift+Z")])
        edit_menu.addAction(redo_act)

        edit_menu.addSeparator()

        copy_act = QtWidgets.QAction("Copy", self)
        copy_act.setShortcut(QtGui.QKeySequence.Copy)
        copy_act.triggered.connect(self._node_graph_view.copySelected)
        edit_menu.addAction(copy_act)

        paste_act = QtWidgets.QAction("Paste", self)
        paste_act.setShortcut(QtGui.QKeySequence.Paste)
        paste_act.triggered.connect(lambda: self._node_graph_view.pasteAtScenePos(None))
        edit_menu.addAction(paste_act)

        dup_act = QtWidgets.QAction("Duplicate", self)
        dup_act.setShortcut(QtGui.QKeySequence("Ctrl+D"))
        dup_act.triggered.connect(self._node_graph_view.duplicateSelected)
        edit_menu.addAction(dup_act)

        sel_all_act = QtWidgets.QAction("Select All", self)
        sel_all_act.setShortcut(QtGui.QKeySequence.SelectAll)
        sel_all_act.triggered.connect(self._node_graph_view.selectAll)
        edit_menu.addAction(sel_all_act)

        edit_menu.addSeparator()

        add_node_act = QtWidgets.QAction("Add Node... (Tab)", self)
        add_node_act.triggered.connect(
            lambda: self._node_graph_view._view._openTabCreator(
                self._node_graph_view._view.viewport().rect().center()
            )
        )
        edit_menu.addAction(add_node_act)

        disable_act = QtWidgets.QAction("Toggle Disable (D)", self)
        disable_act.triggered.connect(self._node_graph_view.toggleDisableSelected)
        edit_menu.addAction(disable_act)

        conn_act = QtWidgets.QAction("Connect Selected (Y)", self)
        conn_act.triggered.connect(self._node_graph_view.connectSelectedNodes)
        edit_menu.addAction(conn_act)

        disc_act = QtWidgets.QAction("Disconnect Inputs (Shift+Y)", self)
        disc_act.triggered.connect(self._node_graph_view.disconnectSelectedNodes)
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
        frame_act.triggered.connect(self._node_graph_view.frameSelected)
        view_menu.addAction(frame_act)

        zin_act = QtWidgets.QAction("Zoom In", self)
        zin_act.setShortcut(QtGui.QKeySequence.ZoomIn)
        zin_act.triggered.connect(self._node_graph_view.zoomIn)
        view_menu.addAction(zin_act)

        zout_act = QtWidgets.QAction("Zoom Out", self)
        zout_act.setShortcut(QtGui.QKeySequence.ZoomOut)
        zout_act.triggered.connect(self._node_graph_view.zoomOut)
        view_menu.addAction(zout_act)

        zreset_act = QtWidgets.QAction("Reset Zoom", self)
        zreset_act.setShortcut(QtGui.QKeySequence("Ctrl+0"))
        zreset_act.triggered.connect(self._node_graph_view.resetZoom)
        view_menu.addAction(zreset_act)

        view_menu.addSeparator()

        toggle_outliner = QtWidgets.QAction("Show Outliner", self)
        toggle_outliner.setCheckable(True)
        toggle_outliner.setChecked(True)
        toggle_outliner.toggled.connect(self.outliner.setVisible)
        view_menu.addAction(toggle_outliner)

        toggle_props = QtWidgets.QAction("Show Properties Panel", self)
        toggle_props.setCheckable(True)
        toggle_props.setChecked(True)
        toggle_props.toggled.connect(self.properties_panel.setVisible)
        view_menu.addAction(toggle_props)

        # Help Menu
        help_menu = self.menuBar().addMenu("&Help")
        docs_action = QtWidgets.QAction("Documentation (GitHub)", self)
        docs_action.triggered.connect(self._openDocsCallback)
        help_menu.addAction(docs_action)

        about_action = QtWidgets.QAction("About NkView", self)
        about_action.triggered.connect(self._showAboutCallback)
        help_menu.addAction(about_action)

    def _setupToolbar(self) -> None:
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.addAction("New", self.newNk)
        tb.addAction("Open", self._openNkFileCallback)
        tb.addAction("Save", self.saveNk)
        tb.addSeparator()
        tb.addAction("Add Node", lambda: self._node_graph_view._view._openTabCreator(
            self._node_graph_view._view.viewport().rect().center()
        ))
        tb.addAction("Connect (Y)", self._node_graph_view.connectSelectedNodes)
        tb.addAction("Disable (D)", self._node_graph_view.toggleDisableSelected)
        tb.addAction("Delete", lambda: self._node_graph_view.deleteSelected(bridge=True))
        tb.addSeparator()
        tb.addAction("Frame (F)", self._node_graph_view.frameSelected)

    def _openNkFileCallback(self) -> None:
        start_dir = (
            os.path.dirname(self._current_file)
            if self._current_file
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
        QtWidgets.QMessageBox.about(
            self,
            "About NkView",
            f"<b>NkView v{nkview.__version__}</b><br>"
            "Cross-platform standalone Nuke (.nk) node graph viewer and editor.<br><br>"
            "Supports Windows, macOS, and Linux.<br>"
            "Original project by Max Wiklund; extended by thomasthinhvu.",
        )


def run() -> None:
    """Run NkView application."""
    args = _setupCli()
    if args.portable:
        utils.setPortableMode(True)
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

    target = args.open or args.file
    if target:
        win.loadNk(target)
    else:
        win.newNk()
    win.show()
    sys.exit(app.exec())
