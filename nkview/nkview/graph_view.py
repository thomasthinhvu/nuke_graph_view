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

from typing import Dict, List, Optional, Set, Tuple

from nkview import constants
from nkview.commands import (
    AddNodeCommand,
    ConnectCommand,
    DeleteNodesCommand,
    DisconnectCommand,
    InsertDotOnWireCommand,
    MoveNodesCommand,
    PasteNodesCommand,
    ResizeBackdropCommand,
    SpliceNodeOnWireCommand,
    SwapInputsCommand,
    ToggleDisableCommand,
)
from nkview.gui_nodes import (
    BackdropNode,
    ConnectionLine,
    DagNode,
    GroupNode,
    GuiNode,
    NkScene,
    PortItem,
    TempConnectionLine,
)
from nkview.navbar import NavigationBar
from nkview.qt import QtCore, QtGui, QtWidgets, event_pos
from nkview.utils import qt_cursor
from nuke_parser.parser import (
    Node,
    createNode,
    parseNk,
    parseNkString,
    uniqueNodeName,
    wouldCreateCycle,
)
from nuke_parser.serializer import serializeSelection

SCENE_BOUNDS = 1_000_000


class MinimapWidget(QtWidgets.QWidget):
    """Interactive corner minimap showing scene overview and current viewport."""

    def __init__(self, graph_view: _NkGraphView):
        super().__init__(graph_view)
        self._view = graph_view
        self.setFixedSize(180, 120)
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, False)
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def _computeBounds(self) -> Tuple[QtCore.QRectF, float, float, float]:
        scene = self._view.scene()
        items_rect = scene.itemsBoundingRect() if scene else QtCore.QRectF()
        vp_rect = self._view.mapToScene(self._view.viewport().rect()).boundingRect()
        total = items_rect.united(vp_rect)
        if total.isNull() or total.width() < 1 or total.height() < 1:
            total = QtCore.QRectF(-200, -150, 400, 300)
        total = total.adjusted(-40, -40, 40, 40)
        sx = (self.width() - 8) / max(1.0, total.width())
        sy = (self.height() - 8) / max(1.0, total.height())
        scale = min(sx, sy)
        ox = 4.0 + (self.width() - 8 - total.width() * scale) / 2.0
        oy = 4.0 + (self.height() - 8 - total.height() * scale) / 2.0
        return total, scale, ox, oy

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor(25, 25, 25, 210))
        painter.setPen(QtGui.QPen(QtGui.QColor(90, 90, 90), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

        scene = self._view.scene()
        if not scene:
            return
        total, scale, ox, oy = self._computeBounds()

        def toMini(pt: QtCore.QPointF) -> QtCore.QPointF:
            return QtCore.QPointF(
                ox + (pt.x() - total.left()) * scale,
                oy + (pt.y() - total.top()) * scale,
            )

        painter.setPen(QtCore.Qt.NoPen)
        for item in scene.items():
            if hasattr(item, "nk_node"):
                r = item.sceneBoundingRect()
                tl = toMini(r.topLeft())
                br = toMini(r.bottomRight())
                col = (
                    constants.SELECTED_COLOR
                    if item.isSelected()
                    else QtGui.QColor(140, 160, 185, 190)
                )
                painter.fillRect(QtCore.QRectF(tl, br), col)

        vp_rect = self._view.mapToScene(self._view.viewport().rect()).boundingRect()
        vtl = toMini(vp_rect.topLeft())
        vbr = toMini(vp_rect.bottomRight())
        painter.setPen(QtGui.QPen(constants.SELECTED_COLOR, 1.5))
        painter.setBrush(QtGui.QColor(250, 154, 0, 35))
        painter.drawRect(QtCore.QRectF(vtl, vbr))

    def _panToMiniPos(self, pos: QtCore.QPointF) -> None:
        total, scale, ox, oy = self._computeBounds()
        sx = total.left() + (pos.x() - ox) / max(1e-6, scale)
        sy = total.top() + (pos.y() - oy) / max(1e-6, scale)
        self._view.centerOn(sx, sy)
        self.update()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.LeftButton:
            self._panToMiniPos(QtCore.QPointF(event_pos(event)))
            event.accept()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.buttons() & QtCore.Qt.LeftButton:
            self._panToMiniPos(QtCore.QPointF(event_pos(event)))
            event.accept()


class QuickFindBar(QtWidgets.QFrame):
    """Floating Nuke-style Ctrl+F quick search bar."""

    def __init__(self, graph_widget: NukeNodeGraphWidget):
        super().__init__(graph_widget)
        self._graph = graph_widget
        self._matches: List[Node] = []
        self._match_idx = -1

        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.setStyleSheet(
            "QFrame { background: rgb(38, 38, 38); border-bottom: 1px solid rgb(20, 20, 20); }"
        )
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(6)

        layout.addWidget(QtWidgets.QLabel("Find:"))
        self._input = QtWidgets.QLineEdit(self)
        self._input.setPlaceholderText("Name, Class, label, or knob value (e.g. .exr)...")
        self._input.textChanged.connect(self._runSearch)
        self._input.returnPressed.connect(self.nextMatch)
        layout.addWidget(self._input, 1)

        self._count_label = QtWidgets.QLabel("0 matches")
        layout.addWidget(self._count_label)

        prev_btn = QtWidgets.QPushButton("Prev")
        prev_btn.clicked.connect(self.prevMatch)
        next_btn = QtWidgets.QPushButton("Next")
        next_btn.clicked.connect(self.nextMatch)
        close_btn = QtWidgets.QPushButton("x")
        close_btn.setFixedWidth(24)
        close_btn.clicked.connect(self.hide)

        layout.addWidget(prev_btn)
        layout.addWidget(next_btn)
        layout.addWidget(close_btn)
        self.hide()

    def openAndFocus(self) -> None:
        self.show()
        self._input.setFocus()
        self._input.selectAll()
        self._runSearch(self._input.text())

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Escape:
            self.hide()
            self._graph._view.setFocus()
            event.accept()
            return
        super().keyPressEvent(event)

    def _runSearch(self, text: str) -> None:
        query = text.strip().lower()
        self._matches = []
        self._match_idx = -1
        container = self._graph.currentContainerNode()
        if container is not None and query:
            for node in container.children():
                if (
                    query in node.name().lower()
                    or query in node.Class().lower()
                    or any(query in str(v).lower() for v in node.editableKnobs().values())
                ):
                    self._matches.append(node)
        self._count_label.setText(f"{len(self._matches)} match(es)")
        if self._matches:
            self._match_idx = 0
            self._graph.focusNode(self._matches[0])

    def nextMatch(self) -> None:
        if not self._matches:
            return
        self._match_idx = (self._match_idx + 1) % len(self._matches)
        self._graph.focusNode(self._matches[self._match_idx])

    def prevMatch(self) -> None:
        if not self._matches:
            return
        self._match_idx = (self._match_idx - 1) % len(self._matches)
        self._graph.focusNode(self._matches[self._match_idx])


class NodeCreatorPopup(QtWidgets.QDialog):
    """Nuke-style Tab searchable node creator popup."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__(parent, QtCore.Qt.Popup)
        self.selected_class: Optional[str] = None
        self.setMinimumWidth(240)
        self.setMaximumHeight(320)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self._search = QtWidgets.QLineEdit(self)
        self._search.setPlaceholderText("Type node class (e.g. Grade, Blur, Dot)...")
        self._search.textChanged.connect(self._filterList)
        self._search.returnPressed.connect(self._acceptCurrent)
        layout.addWidget(self._search)

        self._list = QtWidgets.QListWidget(self)
        self._list.itemActivated.connect(self._onItemActivated)
        layout.addWidget(self._list)

        self._filterList("")
        self._search.setFocus()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up):
            cur = self._list.currentRow()
            nxt = cur + (1 if event.key() == QtCore.Qt.Key_Down else -1)
            if 0 <= nxt < self._list.count():
                self._list.setCurrentRow(nxt)
            event.accept()
            return
        if event.key() == QtCore.Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)

    def _filterList(self, text: str) -> None:
        self._list.clear()
        query = text.strip()
        matches = [
            cls
            for cls in constants.COMMON_NODE_CLASSES
            if not query or query.lower() in cls.lower()
        ]
        for cls in matches:
            self._list.addItem(cls)
        if query and query not in matches:
            item = QtWidgets.QListWidgetItem(f"Create custom: {query}")
            item.setData(QtCore.Qt.UserRole, query)
            self._list.addItem(item)
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def _onItemActivated(self, item: QtWidgets.QListWidgetItem) -> None:
        custom = item.data(QtCore.Qt.UserRole)
        self.selected_class = custom if custom else item.text()
        self.accept()

    def _acceptCurrent(self) -> None:
        item = self._list.currentItem()
        if item is not None:
            self._onItemActivated(item)
        elif self._search.text().strip():
            self.selected_class = self._search.text().strip()
            self.accept()


class _PrivateApi:
    """Private API to interact with QGraphicsScene and QGraphicsView."""

    def __init__(self, node_view: _NkGraphView):
        self._node_view = node_view

    def addGraphicsItemToScene(self, item: QtWidgets.QGraphicsItem) -> None:
        self._node_view.scene().addItem(item)

    def removeGraphicsItemFromScene(self, item: QtWidgets.QGraphicsItem) -> None:
        self._node_view.scene().removeItem(item)

    def selectedItems(self) -> List[QtWidgets.QGraphicsItem]:
        return self._node_view.scene().selectedItems()

    def guiNodeFromPath(self, path: str) -> Optional[GuiNode]:
        return self._node_view._scene_map.get(path)

    def clearSelection(self) -> None:
        self._node_view.scene().clearSelection()


class _NkGraphView(QtWidgets.QGraphicsView):
    """Interactive node graph view supporting node editing, wiring, pan/zoom, and groups."""

    sceneChanged = QtCore.Signal(object)
    sceneLoaded = QtCore.Signal(object)
    scenePath = QtCore.Signal(str)
    selectionChanged = QtCore.Signal()
    statusMessage = QtCore.Signal(str)

    def __init__(self, graph_widget: NukeNodeGraphWidget):
        super().__init__(graph_widget)
        self._graph_widget = graph_widget
        self._scene_map: Dict[str, GuiNode] = {}
        self._last_mouse_pos = QtCore.QPoint()
        self._panning = False
        self._space_held = False

        # Wire drag state.
        self._wire_drag_line: Optional[TempConnectionLine] = None
        self._wire_mode: Optional[str] = None  # "from_out", "from_in", "rewire"
        self._wire_source_node: Optional[Node] = None
        self._wire_target_node: Optional[Node] = None
        self._wire_target_slot: int = 0
        self._rewire_old_target: Optional[Node] = None
        self._rewire_old_slot: int = 0

        self.root: Optional[Node] = None
        self.gui_root: Optional[GroupNode] = None
        self.show_grid: bool = True
        self.snap_to_grid: bool = False

        self.setScene(QtWidgets.QGraphicsScene())
        self.centerOn(0, 0)
        self.setSceneRect(-SCENE_BOUNDS, -SCENE_BOUNDS, SCENE_BOUNDS * 2, SCENE_BOUNDS * 2)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setRenderHint(QtGui.QPainter.Antialiasing)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        self.setResizeAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorViewCenter)

        self.minimap = MinimapWidget(self)
        self._positionMinimap()

    def _positionMinimap(self) -> None:
        margin = 10
        self.minimap.move(
            max(0, self.width() - self.minimap.width() - margin),
            max(0, self.height() - self.minimap.height() - margin),
        )

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._positionMinimap()

    def setScene(self, scene: Optional[QtWidgets.QGraphicsScene]) -> None:
        super().setScene(scene)
        if scene:
            scene.selectionChanged.connect(self.selectionChanged.emit)
            if isinstance(scene, NkScene):
                scene.snap_to_grid = self.snap_to_grid
                scene.nodesMoved.connect(
                    self._onSceneNodesMoved, QtCore.Qt.UniqueConnection
                )
                scene.backdropResized.connect(
                    self._onBackdropResized, QtCore.Qt.UniqueConnection
                )
                scene.nodeDroppedOnWire.connect(
                    self._onNodeDroppedOnWire, QtCore.Qt.UniqueConnection
                )
        if hasattr(self, "minimap"):
            self.minimap.update()

    def _onNodeDroppedOnWire(self, nk_node: Node, wire: ConnectionLine) -> None:
        self._graph_widget.undoStack().push(
            SpliceNodeOnWireCommand(
                self._graph_widget,
                nk_node,
                wire.source.nk_node,
                wire.target.nk_node,
                wire.input_index,
            )
        )

    def _onSceneNodesMoved(self, moves) -> None:
        self._graph_widget.undoStack().push(MoveNodesCommand(self._graph_widget, moves))

    def _onBackdropResized(self, node, old_size, new_size) -> None:
        self._graph_widget.undoStack().push(
            ResizeBackdropCommand(self._graph_widget, node, old_size, new_size)
        )

    def currentContainerNode(self) -> Optional[Node]:
        scene = self.scene()
        if isinstance(scene, NkScene):
            return scene.groupNode().nk_node
        return self.root

    def setSelectStateOnNode(self, node_path: str, state: bool) -> None:
        gui_node = self._scene_map.get(node_path)
        if gui_node:
            gui_node.setSelected(state)

    def guiNodeFromPath(self, node_path: str) -> Optional[GuiNode]:
        return self._scene_map.get(node_path)

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if urls and all(
            url.toLocalFile().lower().endswith((".nk", ".gizmo")) for url in urls
        ):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QtGui.QDragMoveEvent) -> None:
        event.acceptProposedAction()

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                self._graph_widget.requestLoadNk(local)
                event.acceptProposedAction()
                return

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()

        if key == QtCore.Qt.Key_Space:
            self._space_held = True
            self.setCursor(QtCore.Qt.OpenHandCursor)
            event.accept()
            return
        if key == QtCore.Qt.Key_F and mods == QtCore.Qt.NoModifier:
            self.frameSelected()
            event.accept()
            return
        if key == QtCore.Qt.Key_Tab and mods == QtCore.Qt.NoModifier:
            self._openTabCreator(self.mapFromGlobal(QtGui.QCursor.pos()))
            event.accept()
            return
        if key == QtCore.Qt.Key_Period and mods == QtCore.Qt.NoModifier:
            self._graph_widget.addNodeAtScenePos(
                "Dot", self.mapToScene(self.mapFromGlobal(QtGui.QCursor.pos()))
            )
            event.accept()
            return
        if key == QtCore.Qt.Key_D and mods == QtCore.Qt.NoModifier:
            self._graph_widget.toggleDisableSelected()
            event.accept()
            return
        if key == QtCore.Qt.Key_Y and mods == QtCore.Qt.NoModifier:
            self._graph_widget.connectSelectedNodes()
            event.accept()
            return
        if key == QtCore.Qt.Key_Y and (mods & QtCore.Qt.ShiftModifier):
            self._graph_widget.disconnectSelectedNodes()
            event.accept()
            return
        if key == QtCore.Qt.Key_X and (mods & QtCore.Qt.ShiftModifier):
            self._graph_widget.swapSelectedInputs()
            event.accept()
            return
        if key == QtCore.Qt.Key_L and mods == QtCore.Qt.NoModifier:
            self._graph_widget.autoLayoutSelected()
            event.accept()
            return
        if key == QtCore.Qt.Key_B and (mods & QtCore.Qt.AltModifier):
            self._graph_widget.wrapSelectedInBackdrop()
            event.accept()
            return
        if key == QtCore.Qt.Key_G and mods == QtCore.Qt.NoModifier:
            self._graph_widget.toggleSnapToGrid()
            event.accept()
            return
        if key == QtCore.Qt.Key_M and mods == QtCore.Qt.NoModifier:
            self.minimap.setVisible(not self.minimap.isVisible())
            event.accept()
            return
        if key in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace):
            bridge = not bool(mods & QtCore.Qt.ShiftModifier)
            self._graph_widget.deleteSelected(bridge=bridge)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Space:
            self._space_held = False
            if not self._panning:
                self.unsetCursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        item = self.itemAt(event_pos(event))
        if isinstance(item, GroupNode):
            self.stepIntoNode(item)
            return
        super().mouseDoubleClickEvent(event)

    def stepIntoNode(self, gui_node: GroupNode) -> None:
        nk_node = gui_node.nk_node
        if nk_node.children() or nk_node.Class() in ("Group", "Root", "LiveGroup", "Gizmo"):
            if isinstance(self.scene(), NkScene):
                viewport_rect = self.mapToScene(self.viewport().geometry()).boundingRect()
                self.scene().groupNode().setViewportRect(viewport_rect)

            self.scene().clearSelection()
            self.setScene(gui_node.getScene())

            rect = gui_node.viewportRect()
            if rect:
                self.fitInView(rect, QtCore.Qt.KeepAspectRatio)
            else:
                self.frameSelected()
            self.sceneChanged.emit(gui_node)

    def frameSelected(self) -> None:
        selected = [i for i in self.scene().selectedItems() if not isinstance(i, ConnectionLine)]
        box = QtCore.QRectF()
        for item in selected:
            box = box.united(item.sceneBoundingRect())

        if box.isNull():
            box = self.scene().itemsBoundingRect()
        if box.isNull():
            box = QtCore.QRectF(-200, -150, 400, 300)

        box_in_screen_space = self.mapFromScene(box).boundingRect()
        screen_rect = self.viewport().rect()
        offset = 40
        if (
            box_in_screen_space.width() < screen_rect.width()
            or box_in_screen_space.height() < screen_rect.height()
        ):
            box.adjust(-offset / 2.0, -offset / 2.0, float(offset), float(offset))

        self.fitInView(box, QtCore.Qt.KeepAspectRatio)

    def newScene(self) -> None:
        self._scene_map = {}
        self.root = Node("Root", {"inputs": 0, "name": "Untitled.nk"})
        self.gui_root = GroupNode(self.root, self._scene_map)
        self.setScene(self.gui_root.getScene())
        self.resetTransform()
        self.centerOn(0, 0)
        self.sceneLoaded.emit(self.gui_root)

    @qt_cursor
    def loadNk(self, file_path: str) -> None:
        if not file_path.lower().endswith((".nk", ".gizmo")):
            self.setScene(QtWidgets.QGraphicsScene())
            self.sceneLoaded.emit(None)
            return

        self._scene_map = {}
        self.root = parseNk(file_path)
        self.gui_root = GroupNode(self.root, self._scene_map)
        self.setScene(self.gui_root.getScene())
        self.frameSelected()
        self.sceneLoaded.emit(self.gui_root)
        self.scenePath.emit(file_path)

    def _findDagNodeAt(self, scene_pos: QtCore.QPointF) -> Optional[DagNode]:
        for item in self.scene().items(scene_pos):
            if isinstance(item, PortItem):
                return item.parent_node
            if isinstance(item, DagNode):
                return item
        return None

    def _findPortAt(self, scene_pos: QtCore.QPointF) -> Optional[PortItem]:
        for item in self.scene().items(scene_pos):
            if isinstance(item, PortItem):
                return item
        return None

    def _startWireDrag(self, start_pos: QtCore.QPointF) -> None:
        self._wire_drag_line = TempConnectionLine(start_pos)
        self.scene().addItem(self._wire_drag_line)

    def _finishWireDrag(self, scene_pos: QtCore.QPointF) -> None:
        if self._wire_drag_line:
            if self._wire_drag_line.scene() is self.scene():
                self.scene().removeItem(self._wire_drag_line)
            self._wire_drag_line = None

        port = self._findPortAt(scene_pos)
        dag = self._findDagNodeAt(scene_pos)

        if self._wire_mode == "from_out" and self._wire_source_node is not None:
            target_node: Optional[Node] = None
            slot = 0
            if port and port.port_type == "in":
                target_node = port.parent_node.nk_node
                slot = port.index
            elif dag and dag.nk_node is not self._wire_source_node:
                target_node = dag.nk_node
                slot = self._pickBestFreeSlot(target_node)

            if target_node is not None and not wouldCreateCycle(
                self._wire_source_node, target_node
            ):
                self._graph_widget.undoStack().push(
                    ConnectCommand(
                        self._graph_widget, self._wire_source_node, target_node, slot
                    )
                )
            elif target_node is not None:
                self.statusMessage.emit("Cannot connect: cycle detected!")

        elif self._wire_mode == "from_in" and self._wire_target_node is not None:
            if dag and dag.nk_node is not self._wire_target_node:
                if not wouldCreateCycle(dag.nk_node, self._wire_target_node):
                    self._graph_widget.undoStack().push(
                        ConnectCommand(
                            self._graph_widget,
                            dag.nk_node,
                            self._wire_target_node,
                            self._wire_target_slot,
                        )
                    )
                else:
                    self.statusMessage.emit("Cannot connect: cycle detected!")

        elif self._wire_mode == "rewire" and self._rewire_old_target is not None:
            if port and port.port_type == "in":
                new_target = port.parent_node.nk_node
                new_slot = port.index
            elif dag:
                new_target = dag.nk_node
                new_slot = self._pickBestFreeSlot(new_target)
            else:
                new_target = None
                new_slot = 0

            if (
                new_target is not None
                and self._wire_source_node is not None
                and not wouldCreateCycle(self._wire_source_node, new_target)
            ):
                stack = self._graph_widget.undoStack()
                stack.beginMacro("Rewire")
                stack.push(
                    DisconnectCommand(
                        self._graph_widget, self._rewire_old_target, self._rewire_old_slot
                    )
                )
                stack.push(
                    ConnectCommand(
                        self._graph_widget, self._wire_source_node, new_target, new_slot
                    )
                )
                stack.endMacro()
            elif new_target is None:
                # Dropped on empty canvas -> disconnect wire.
                self._graph_widget.undoStack().push(
                    DisconnectCommand(
                        self._graph_widget, self._rewire_old_target, self._rewire_old_slot
                    )
                )

        self._wire_mode = None
        self._wire_source_node = None
        self._wire_target_node = None
        self._rewire_old_target = None

    @staticmethod
    def _pickBestFreeSlot(target_node: Node) -> int:
        slots = target_node.inputSlots()
        for i, inp in enumerate(slots):
            if inp is None:
                return i
        if target_node.Class() in (
            "Merge2",
            "Switch",
            "Scene",
            "Viewer",
            "Group",
            "ContactSheet",
            "AppendClip",
        ):
            return len(slots)
        return 0

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event_pos(event)
        if event.button() == QtCore.Qt.MouseButton.MiddleButton or (
            event.button() == QtCore.Qt.MouseButton.LeftButton
            and (self._space_held or bool(event.modifiers() & QtCore.Qt.AltModifier))
        ):
            self._panning = True
            self._last_mouse_pos = pos
            self.setCursor(QtCore.Qt.ClosedHandCursor)
            event.accept()
            return

        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            scene_pos = self.mapToScene(pos)
            port = self._findPortAt(scene_pos)
            if port is not None:
                if port.port_type == "out":
                    self._wire_mode = "from_out"
                    self._wire_source_node = port.parent_node.nk_node
                    self._startWireDrag(port.sceneCenter())
                else:
                    self._wire_mode = "from_in"
                    self._wire_target_node = port.parent_node.nk_node
                    self._wire_target_slot = port.index
                    self._startWireDrag(port.sceneCenter())
                event.accept()
                return

            item = self.itemAt(pos)
            if isinstance(item, ConnectionLine) and (
                item.isSelected()
                or QtCore.QLineF(scene_pos, item.line().p1()).length() < 20.0
            ):
                # Dragging near arrow/head end of a wire lets you rewire or drop to disconnect.
                if QtCore.QLineF(scene_pos, item.line().p1()).length() < 24.0:
                    self._wire_mode = "rewire"
                    self._wire_source_node = item.source.nk_node
                    self._rewire_old_target = item.target.nk_node
                    self._rewire_old_slot = item.input_index
                    self._startWireDrag(item.source.center())
                    event.accept()
                    return

        if event.button() == QtCore.Qt.MouseButton.RightButton:
            self._showContextMenu(pos)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event_pos(event)
        if self._panning:
            mouse_delta = self.mapToScene(pos) - self.mapToScene(self._last_mouse_pos)
            self.pan(mouse_delta)
            self._last_mouse_pos = pos
            event.accept()
            return

        if self._wire_drag_line is not None:
            scene_pos = self.mapToScene(pos)
            self._wire_drag_line.updateEnd(scene_pos)
            dag = self._findDagNodeAt(scene_pos)
            valid = True
            if dag is not None:
                if self._wire_mode in ("from_out", "rewire") and self._wire_source_node:
                    valid = not wouldCreateCycle(self._wire_source_node, dag.nk_node)
                elif self._wire_mode == "from_in" and self._wire_target_node:
                    valid = not wouldCreateCycle(dag.nk_node, self._wire_target_node)
            self._wire_drag_line.setValid(valid)
            event.accept()
            return

        super().mouseMoveEvent(event)
        self._last_mouse_pos = pos

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            self.setCursor(
                QtCore.Qt.OpenHandCursor if self._space_held else QtCore.Qt.ArrowCursor
            )
            if not self._space_held:
                self.unsetCursor()
            event.accept()
            return

        if self._wire_drag_line is not None:
            self._finishWireDrag(self.mapToScene(event_pos(event)))
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.accept()
        pixel_y = event.pixelDelta().y()
        angle_y = event.angleDelta().y()
        step = pixel_y if pixel_y != 0 else angle_y
        if step == 0:
            return
        factor = 1.08 if step > 0 else 1.0 / 1.08
        current_scale = self.transform().m11()
        new_scale = current_scale * factor
        if new_scale > 6.0 and factor > 1.0:
            return
        if new_scale < 0.05 and factor < 1.0:
            return
        self.setTransformationAnchor(
            QtWidgets.QGraphicsView.ViewportAnchor.AnchorUnderMouse
        )
        self.scale(factor, factor)

    def zoomBy(self, factor: float) -> None:
        new_scale = self.transform().m11() * factor
        if 0.05 <= new_scale <= 6.0:
            self.setTransformationAnchor(
                QtWidgets.QGraphicsView.ViewportAnchor.AnchorViewCenter
            )
            self.scale(factor, factor)

    def pan(self, delta: QtCore.QPointF) -> None:
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.NoAnchor)
        self.translate(delta.x(), delta.y())

    def drawBackground(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        painter.fillRect(rect, QtGui.QColor(59, 59, 59))
        if not self.show_grid:
            return
        lod = painter.worldTransform().m11()
        if lod < 0.25:
            return
        grid = 20
        left = int(rect.left()) - (int(rect.left()) % grid)
        top = int(rect.top()) - (int(rect.top()) % grid)
        minor_lines = []
        major_lines = []
        for x in range(left, int(rect.right()) + grid, grid):
            line = QtCore.QLineF(x, rect.top(), x, rect.bottom())
            if x % 100 == 0:
                major_lines.append(line)
            else:
                minor_lines.append(line)
        for y in range(top, int(rect.bottom()) + grid, grid):
            line = QtCore.QLineF(rect.left(), y, rect.right(), y)
            if y % 100 == 0:
                major_lines.append(line)
            else:
                minor_lines.append(line)
        if lod >= 0.45 and minor_lines:
            painter.setPen(QtGui.QPen(QtGui.QColor(68, 68, 68), 0))
            painter.drawLines(minor_lines)
        if major_lines:
            painter.setPen(QtGui.QPen(QtGui.QColor(46, 46, 46), 0))
            painter.drawLines(major_lines)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        super().paintEvent(event)
        if hasattr(self, "minimap") and self.minimap.isVisible():
            self.minimap.update()

    def _openTabCreator(self, view_pos: QtCore.QPoint) -> None:
        popup = NodeCreatorPopup(self)
        popup.move(self.mapToGlobal(view_pos))
        if popup.exec() == QtWidgets.QDialog.Accepted and popup.selected_class:
            self._graph_widget.addNodeAtScenePos(
                popup.selected_class, self.mapToScene(view_pos)
            )

    def _showContextMenu(self, view_pos: QtCore.QPoint) -> None:
        scene_pos = self.mapToScene(view_pos)
        item = self.itemAt(view_pos)
        menu = QtWidgets.QMenu(self)

        if isinstance(item, ConnectionLine):
            act_dot = menu.addAction("Insert Dot on Wire")
            act_disc = menu.addAction("Disconnect Wire (Del)")
            chosen = menu.exec(self.mapToGlobal(view_pos))
            if chosen == act_dot:
                parent = self.currentContainerNode()
                if parent is not None:
                    self._graph_widget.undoStack().push(
                        InsertDotOnWireCommand(
                            self._graph_widget,
                            parent,
                            item.source.nk_node,
                            item.target.nk_node,
                            item.input_index,
                            int(round(scene_pos.x())),
                            int(round(scene_pos.y())),
                        )
                    )
            elif chosen == act_disc:
                self._graph_widget.undoStack().push(
                    DisconnectCommand(
                        self._graph_widget, item.target.nk_node, item.input_index
                    )
                )
            return

        if isinstance(item, DagNode) or (
            isinstance(item, PortItem) and isinstance(item.parent_node, DagNode)
        ):
            dag = item.parent_node if isinstance(item, PortItem) else item
            if not dag.isSelected():
                self.scene().clearSelection()
                dag.setSelected(True)

            act_enter = (
                menu.addAction("Enter Group")
                if isinstance(dag, GroupNode)
                else None
            )
            act_disable = menu.addAction("Toggle Disable (D)")
            act_connect = menu.addAction("Connect Selected (Y)")
            act_disc = menu.addAction("Disconnect Inputs (Shift+Y)")
            menu.addSeparator()
            act_copy = menu.addAction("Copy")
            act_dup = menu.addAction("Duplicate")
            menu.addSeparator()
            act_del_bridge = menu.addAction("Delete (Bridge Pipe) (Del)")
            act_del_only = menu.addAction("Delete (Disconnect) (Shift+Del)")

            chosen = menu.exec(self.mapToGlobal(view_pos))
            if chosen is None:
                return
            if chosen == act_enter and isinstance(dag, GroupNode):
                self.stepIntoNode(dag)
            elif chosen == act_disable:
                self._graph_widget.toggleDisableSelected()
            elif chosen == act_connect:
                self._graph_widget.connectSelectedNodes()
            elif chosen == act_disc:
                self._graph_widget.disconnectSelectedNodes()
            elif chosen == act_copy:
                self._graph_widget.copySelected()
            elif chosen == act_dup:
                self._graph_widget.duplicateSelected()
            elif chosen == act_del_bridge:
                self._graph_widget.deleteSelected(bridge=True)
            elif chosen == act_del_only:
                self._graph_widget.deleteSelected(bridge=False)
            return

        # Canvas menu
        act_add = menu.addAction("Add Node... (Tab)")
        act_dot = menu.addAction("Add Dot (.)")
        act_backdrop = menu.addAction("Add BackdropNode")
        act_note = menu.addAction("Add StickyNote")
        menu.addSeparator()
        act_paste = menu.addAction("Paste")
        act_paste.setEnabled(bool(self._graph_widget._clipboard))
        act_frame = menu.addAction("Frame All / Selected (F)")

        chosen = menu.exec(self.mapToGlobal(view_pos))
        if chosen == act_add:
            self._openTabCreator(view_pos)
        elif chosen == act_dot:
            self._graph_widget.addNodeAtScenePos("Dot", scene_pos)
        elif chosen == act_backdrop:
            self._graph_widget.addNodeAtScenePos("BackdropNode", scene_pos)
        elif chosen == act_note:
            self._graph_widget.addNodeAtScenePos("StickyNote", scene_pos)
        elif chosen == act_paste:
            self._graph_widget.pasteAtScenePos(scene_pos)
        elif chosen == act_frame:
            self.frameSelected()


class NukeNodeGraphWidget(QtWidgets.QWidget):
    """Nuke node-graph widget with editing, Undo/Redo, and group navigation."""

    scenePath = QtCore.Signal(str)
    sceneLoaded = QtCore.Signal(object)
    selectionChanged = QtCore.Signal(object)
    graphModified = QtCore.Signal(bool)  # rebuild_outliner
    loadRequested = QtCore.Signal(str)
    statusMessage = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__(parent)
        self._undo_stack = QtGui.QUndoStack(self)
        self._clipboard: List[Node] = []

        self.nav_bar = NavigationBar(self)
        self.find_bar = QuickFindBar(self)
        self._view = _NkGraphView(self)
        font = QtGui.QFont()
        font.setPointSize(12)
        self.nav_bar.setFont(font)

        layout = QtWidgets.QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.nav_bar)
        layout.addWidget(self.find_bar)
        layout.addWidget(self._view)
        self.setLayout(layout)

        self._private_api = _PrivateApi(self._view)

        self._view.sceneChanged.connect(self.nav_bar.addItem)
        self._view.sceneLoaded.connect(self._sceneLoadedCallback)
        self._view.sceneLoaded.connect(self.sceneLoaded.emit)
        self._view.scenePath.connect(self.scenePath.emit)
        self._view.statusMessage.connect(self.statusMessage.emit)
        self.nav_bar.change_path.connect(self._changeSceneCallback)
        self._view.selectionChanged.connect(self._selectionChangedCallback)

        self.frameSelected = self._view.frameSelected

    def undoStack(self) -> QtGui.QUndoStack:
        return self._undo_stack

    def rootNode(self) -> Optional[Node]:
        return self._view.root

    def currentContainerNode(self) -> Optional[Node]:
        return self._view.currentContainerNode()

    def loadNk(self, file_path: str) -> None:
        self._undo_stack.clear()
        self._view.loadNk(file_path)

    def newScene(self) -> None:
        self._undo_stack.clear()
        self._view.newScene()

    def requestLoadNk(self, file_path: str) -> None:
        self.loadRequested.emit(file_path)

    def privateApi(self) -> _PrivateApi:
        return self._private_api

    def selectedNodes(self) -> Tuple[Node, ...]:
        return tuple(
            item.nk_node
            for item in self._view.scene().selectedItems()
            if hasattr(item, "nk_node")
        )

    def selectedWires(self) -> Tuple[ConnectionLine, ...]:
        return tuple(
            item
            for item in self._view.scene().selectedItems()
            if isinstance(item, ConnectionLine)
        )

    def selectNodeObjects(self, nodes: List[Node]) -> None:
        scene = self._view.scene()
        if not isinstance(scene, NkScene):
            return
        scene.clearSelection()
        for n in nodes:
            gui = scene.guiNodeFor(n)
            if gui:
                gui.setSelected(True)

    def refreshNodeVisual(self, node: Node) -> None:
        scene = self._view.scene()
        if isinstance(scene, NkScene):
            scene.updateNodeVisual(node)

    def notifyGraphModified(self, rebuild_outliner: bool = False) -> None:
        self.graphModified.emit(rebuild_outliner)

    def onNodeAdded(self, parent: Node, node: Node) -> None:
        gui_parent = self._view.guiNodeFromPath(parent.path())
        if isinstance(gui_parent, GroupNode):
            gui_parent.getScene().addGuiNode(node, rebuild_wires=True)
            self.selectNodeObjects([node])
        self.graphModified.emit(True)

    def onNodeRemoved(self, parent: Node, node: Node) -> None:
        gui_parent = self._view.guiNodeFromPath(parent.path())
        if isinstance(gui_parent, GroupNode):
            gui_parent.getScene().removeGuiNode(node, rebuild_wires=True)
        self.graphModified.emit(True)

    def onNodesBulkChanged(self, parent: Optional[Node]) -> None:
        if parent is None:
            return
        gui_parent = self._view.guiNodeFromPath(parent.path())
        if not isinstance(gui_parent, GroupNode):
            return
        scene = gui_parent.getScene()
        current_children = set(parent.children())
        existing_gui = set(scene._node_map.keys())
        for removed in existing_gui - current_children:
            scene.removeGuiNode(removed, rebuild_wires=False)
        for added in current_children - existing_gui:
            scene.addGuiNode(added, rebuild_wires=False)
        scene.rebuildConnections()
        self.graphModified.emit(True)

    def onWiringChanged(self, parent: Optional[Node]) -> None:
        if parent is None:
            return
        gui_parent = self._view.guiNodeFromPath(parent.path())
        if isinstance(gui_parent, GroupNode):
            gui_parent.getScene().rebuildConnections()
        self.graphModified.emit(False)

    def onNodeRenamed(self, node: Node) -> None:
        scene = self._view.scene()
        if isinstance(scene, NkScene):
            scene.refreshSceneMapKeys()
            scene.updateNodeVisual(node)
        self.graphModified.emit(True)

    def addNodeAtScenePos(self, class_: str, scene_pos: QtCore.QPointF) -> None:
        parent = self.currentContainerNode()
        if parent is None:
            return
        selected = self.selectedNodes()
        upstream = selected[0] if selected else None
        if upstream is not None and class_ not in ("BackdropNode", "StickyNote"):
            x = int(upstream.xpos() or 0)
            y = int((upstream.ypos() or 0) + 70)
        else:
            x = int(round(scene_pos.x()))
            y = int(round(scene_pos.y()))
        new_node = createNode(class_, parent=None, xpos=x, ypos=y)
        from nuke_parser.parser import uniqueNodeName

        new_node._knobs["name"] = uniqueNodeName(parent, class_)
        connect_from = upstream if new_node.inputCount() > 0 else None
        self._undo_stack.push(
            AddNodeCommand(self, parent, new_node, connect_from=connect_from, connect_slot=0)
        )

    def deleteSelected(self, bridge: bool = True) -> None:
        wires = self.selectedWires()
        nodes = list(self.selectedNodes())
        parent = self.currentContainerNode()

        if nodes and parent is not None:
            self._undo_stack.push(
                DeleteNodesCommand(self, parent, nodes, bridge=bridge)
            )
            return

        if wires:
            self._undo_stack.beginMacro("Disconnect Wire(s)")
            for w in wires:
                self._undo_stack.push(
                    DisconnectCommand(self, w.target.nk_node, w.input_index)
                )
            self._undo_stack.endMacro()

    def toggleDisableSelected(self) -> None:
        nodes = list(self.selectedNodes())
        if nodes:
            self._undo_stack.push(ToggleDisableCommand(self, nodes))

    def connectSelectedNodes(self) -> None:
        nodes = list(self.selectedNodes())
        if len(nodes) < 2:
            self.statusMessage.emit("Select at least 2 nodes to connect (source then target).")
            return
        # Sort top-to-bottom by ypos so pipe flows naturally downward.
        ordered = sorted(nodes, key=lambda n: (n.ypos() or 0, n.xpos() or 0))
        self._undo_stack.beginMacro("Connect Nodes")
        for src, tgt in zip(ordered, ordered[1:]):
            if not wouldCreateCycle(src, tgt):
                slot = _NkGraphView._pickBestFreeSlot(tgt)
                self._undo_stack.push(ConnectCommand(self, src, tgt, slot))
        self._undo_stack.endMacro()

    def disconnectSelectedNodes(self) -> None:
        nodes = list(self.selectedNodes())
        if not nodes:
            return
        self._undo_stack.beginMacro("Disconnect Inputs")
        for n in nodes:
            for idx, inp in enumerate(n.inputSlots()):
                if inp is not None:
                    self._undo_stack.push(DisconnectCommand(self, n, idx))
        self._undo_stack.endMacro()

    def copySelected(self) -> None:
        nodes = list(self.selectedNodes())
        if nodes:
            self._clipboard = nodes
            nk_text = serializeSelection(nodes)
            cb = QtWidgets.QApplication.clipboard()
            if cb is not None and nk_text:
                cb.setText(nk_text)
            self.statusMessage.emit(f"Copied {len(nodes)} node(s) (Nuke clipboard ready)")

    def pasteAtScenePos(self, scene_pos: Optional[QtCore.QPointF] = None) -> None:
        parent = self.currentContainerNode()
        if parent is None:
            return

        nodes_to_paste: List[Node] = []
        cb = QtWidgets.QApplication.clipboard()
        cb_text = cb.text().strip() if cb is not None else ""
        if cb_text and "{" in cb_text and "}" in cb_text:
            try:
                parsed = parseNkString(cb_text)
                if parsed.children():
                    nodes_to_paste = list(parsed.children())
            except Exception:
                nodes_to_paste = []

        if not nodes_to_paste:
            nodes_to_paste = list(self._clipboard)
        if not nodes_to_paste:
            return

        if scene_pos is not None:
            min_x = min((n.xpos() or 0) for n in nodes_to_paste)
            min_y = min((n.ypos() or 0) for n in nodes_to_paste)
            offset = (int(round(scene_pos.x() - min_x)), int(round(scene_pos.y() - min_y)))
        else:
            offset = (40, 40)
        self._undo_stack.push(PasteNodesCommand(self, parent, nodes_to_paste, offset=offset))

    def swapSelectedInputs(self) -> None:
        nodes = [n for n in self.selectedNodes() if n.inputCount() >= 2]
        if nodes:
            self._undo_stack.push(SwapInputsCommand(self, nodes))

    def wrapSelectedInBackdrop(self) -> None:
        parent = self.currentContainerNode()
        scene = self._view.scene()
        if parent is None or not isinstance(scene, NkScene):
            return
        selected = [
            item for item in scene.selectedItems()
            if hasattr(item, "nk_node") and not isinstance(item, BackdropNode)
        ]
        if not selected:
            self.addNodeAtScenePos("BackdropNode", QtCore.QPointF(0, 0))
            return
        box = QtCore.QRectF()
        for item in selected:
            box = box.united(item.sceneBoundingRect())
        pad = 40.0
        bx = int(round(box.left() - pad))
        by = int(round(box.top() - pad - 20))
        bw = max(140, int(round(box.width() + pad * 2)))
        bh = max(100, int(round(box.height() + pad * 2 + 20)))
        bd = createNode(
            "BackdropNode",
            parent=None,
            xpos=bx,
            ypos=by,
            knobs={"bdwidth": bw, "bdheight": bh, "label": "Backdrop"},
        )
        bd._knobs["name"] = uniqueNodeName(parent, "BackdropNode")
        self._undo_stack.push(AddNodeCommand(self, parent, bd))

    def autoLayoutSelected(self) -> None:
        parent = self.currentContainerNode()
        if parent is None:
            return
        nodes = list(self.selectedNodes())
        if len(nodes) < 2:
            nodes = list(parent.children())
        if len(nodes) < 2:
            return
        node_set = set(nodes)
        # Compute topological levels among selected nodes.
        depth: Dict[Node, int] = {n: 0 for n in nodes}
        changed = True
        for _ in range(len(nodes)):
            if not changed:
                break
            changed = False
            for n in nodes:
                for inp in n.inputs():
                    if inp in node_set and depth[n] <= depth[inp]:
                        depth[n] = depth[inp] + 1
                        changed = True

        levels: Dict[int, List[Node]] = {}
        for n, d in depth.items():
            levels.setdefault(d, []).append(n)

        base_x = min((n.xpos() or 0) for n in nodes)
        base_y = min((n.ypos() or 0) for n in nodes)
        moves: List[Tuple[Node, Tuple[int, int], Tuple[int, int]]] = []
        y_cursor = base_y
        for lvl in sorted(levels.keys()):
            row = sorted(levels[lvl], key=lambda x: (x.xpos() or 0))
            x_cursor = base_x
            for n in row:
                old_pos = (n.xpos() or 0, n.ypos() or 0)
                new_pos = (x_cursor, y_cursor)
                if old_pos != new_pos:
                    moves.append((n, old_pos, new_pos))
                x_cursor += 120
            y_cursor += 80
        if moves:
            self._undo_stack.push(MoveNodesCommand(self, moves))

    def toggleSnapToGrid(self) -> None:
        self._view.snap_to_grid = not self._view.snap_to_grid
        scene = self._view.scene()
        if isinstance(scene, NkScene):
            scene.snap_to_grid = self._view.snap_to_grid
        self.statusMessage.emit(
            f"Snap to Grid: {'ON' if self._view.snap_to_grid else 'OFF'}"
        )

    def toggleGrid(self, visible: bool) -> None:
        self._view.show_grid = visible
        self._view.viewport().update()

    def toggleMinimap(self, visible: bool) -> None:
        self._view.minimap.setVisible(visible)

    def openQuickFind(self) -> None:
        self.find_bar.openAndFocus()

    def focusNode(self, node: Node) -> None:
        """Navigate into parent group if needed, select `node`, and frame it."""
        parent = node.parent()
        if parent is not None and parent is not self.currentContainerNode():
            if parent.Class() in ("Root", "LiveGroupInfo"):
                if self.nav_bar._items:
                    self.nav_bar._setTailItem(self.nav_bar._items[0])
            else:
                self.navigateToNode(parent.path())
        self.selectNodeObjects([node])
        self.frameSelected()

    def setDiffHighlight(self, added: Set[str], modified: Set[str]) -> None:
        if self._view.gui_root is not None:
            self._view.gui_root.getScene().setDiffMap(added, modified)

    def duplicateSelected(self) -> None:
        nodes = list(self.selectedNodes())
        parent = self.currentContainerNode()
        if nodes and parent is not None:
            self._undo_stack.push(PasteNodesCommand(self, parent, nodes, offset=(40, 40)))

    def selectAll(self) -> None:
        for item in self._view.scene().items():
            if hasattr(item, "nk_node"):
                item.setSelected(True)

    def zoomIn(self) -> None:
        self._view.zoomBy(1.2)

    def zoomOut(self) -> None:
        self._view.zoomBy(1.0 / 1.2)

    def resetZoom(self) -> None:
        self._view.resetTransform()

    def _sceneLoadedCallback(self, root_node: Optional[GroupNode]) -> None:
        self.nav_bar.clear()
        if root_node is not None:
            self.nav_bar.addItem(root_node)

    def _changeSceneCallback(self, node: GroupNode) -> None:
        if isinstance(self._view.scene(), NkScene):
            viewport_rect = self._view.mapToScene(
                self._view.viewport().geometry()
            ).boundingRect()
            self._view.scene().groupNode().setViewportRect(viewport_rect)

        self._view.setScene(node.getScene())
        self._view.scene().clearSelection()

        rect = node.viewportRect()
        if rect:
            self._view.fitInView(rect, QtCore.Qt.KeepAspectRatio)
        else:
            self.frameSelected()

    def _selectionChangedCallback(self) -> None:
        self.selectionChanged.emit(
            [
                item.nk_node.path()
                for item in self._view.scene().selectedItems()
                if hasattr(item, "nk_node")
            ]
        )

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        self.frameSelected()

    def selectNodes(self, node_paths: List[str]) -> None:
        for path in node_paths:
            self._view.setSelectStateOnNode(path, True)

    def deselectNodes(self, node_paths: List[str]) -> None:
        for path in node_paths:
            self._view.setSelectStateOnNode(path, False)

    def navigateToNode(self, path: str) -> None:
        gui_node = self._view.guiNodeFromPath(path)
        if not gui_node:
            return
        if not (
            gui_node.nk_node.isGizmo()
            or gui_node.nk_node.Class() in ("Group", "LiveGroup", "Gizmo", "VariableGroup")
        ):
            return

        nodes = []
        node: Optional[Node] = gui_node.nk_node
        while node:
            nodes.insert(0, self._view.guiNodeFromPath(node.path()))
            node = node.parent()

        if self.nav_bar.getHead() == gui_node:
            return
        self.nav_bar.clear()
        for n in nodes:
            if isinstance(n, GroupNode):
                self._view.stepIntoNode(n)
