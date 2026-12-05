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
import re
from typing import Any, List, Optional, Union

from nkview.icons import nodeIcon
from nkview.qt import QtCore, QtGui, QtWidgets
from nuke_parser.parser import Node, ROOT_NODE_CLASSES

NodePathRole = QtCore.Qt.UserRole + 1
NodeClassRole = QtCore.Qt.UserRole + 2
NodeObjRole = QtCore.Qt.UserRole + 3


class NodeItem(QtGui.QStandardItem):
    """Outliner tree item representing a Nuke node."""

    def __init__(self, node: Node):
        super().__init__()
        self.node = node
        if node.children():
            self._icon = nodeIcon("Group")
        else:
            self._icon = nodeIcon(self.node.Class())

    def data(self, role: int = QtCore.Qt.ItemDataRole.DisplayRole) -> Any:
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            name = self.node.nodeName()
            return f"{name} [disabled]" if self.node.disable() else name
        if role == NodePathRole:
            return self.node.path()
        if role == NodeClassRole:
            return self.node.Class()
        if role == NodeObjRole:
            return self.node
        if role == QtCore.Qt.ItemDataRole.DecorationRole:
            return self._icon
        if role == QtCore.Qt.ItemDataRole.ForegroundRole and self.node.disable():
            return QtGui.QBrush(QtGui.QColor(150, 150, 150))
        return super().data(role)


class OutlinerModel(QtGui.QStandardItemModel):
    def __init__(self):
        super().__init__()
        self._zoom_factor = 1.0

    def zoomFactor(self) -> float:
        return self._zoom_factor

    def setZoomFactor(self, value: float) -> None:
        self._zoom_factor = max(0.6, min(2.5, float(value)))

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.ItemDataRole.DisplayRole) -> Any:
        if role == QtCore.Qt.ItemDataRole.FontRole:
            font = QtGui.QFont()
            font.setPointSizeF(11.0 * self.zoomFactor())
            return font
        if role == QtCore.Qt.ItemDataRole.SizeHintRole:
            return QtCore.QSize(0, int(round(24 * self.zoomFactor())))
        return super().data(index, role)

    def flags(self, index: QtCore.QModelIndex) -> QtCore.Qt.ItemFlag:
        flags = QtCore.Qt.ItemFlag.ItemIsEnabled
        if index.data(NodeClassRole) not in ROOT_NODE_CLASSES:
            flags |= QtCore.Qt.ItemFlag.ItemIsSelectable
        return flags


class OutlinerFilterModel(QtCore.QSortFilterProxyModel):
    def __init__(self, source_model: OutlinerModel):
        super().__init__()
        self.filter: Union[None, re.Pattern] = None
        self.setSourceModel(source_model)

    def setFilter(self, pattern: Union[re.Pattern, None]) -> None:
        if hasattr(self, "beginFilterChange") and hasattr(self, "endFilterChange"):
            self.beginFilterChange()
            self.filter = pattern
            self.endFilterChange()
        else:
            self.filter = pattern
            self.invalidateFilter()

    def filterAcceptsRow(
        self, source_row: int, source_parent: QtCore.QModelIndex
    ) -> bool:
        if not source_parent.isValid():
            return True

        index = self.sourceModel().index(source_row, 0, source_parent)
        for row in range(self.sourceModel().rowCount(index)):
            if self.filterAcceptsRow(row, index):
                return True

        if self.sourceModel().rowCount(index):
            return False

        path = index.data(NodePathRole) or ""
        if self.filter and not self.filter.search(path):
            return False
        return True


class TreeView(QtWidgets.QTreeView):
    deleteRequested = QtCore.Signal()
    disableRequested = QtCore.Signal()

    def __init__(self, parent: Optional[QtWidgets.QWidget]):
        super().__init__(parent)
        self._scene_map = {}
        self.source_model = OutlinerModel()
        self.filter_model = OutlinerFilterModel(self.source_model)
        self.setModel(self.filter_model)
        self.setIconSize(QtCore.QSize(22, 22))
        self.setExpandsOnDoubleClick(False)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._onContextMenu)

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        if event.modifiers() & QtCore.Qt.ControlModifier:
            event.accept()
            delta = 0.09 if event.angleDelta().y() > 0 else -0.09
            self.source_model.setZoomFactor(self.source_model.zoomFactor() + delta)
            zf = self.source_model.zoomFactor()
            self.setIconSize(QtCore.QSize(int(round(22 * zf)), int(round(22 * zf))))
            self.setIndentation(int(round(20 * zf)))
            self.repaint()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace):
            self.deleteRequested.emit()
            event.accept()
            return
        if event.key() == QtCore.Qt.Key_D and event.modifiers() == QtCore.Qt.NoModifier:
            self.disableRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _onContextMenu(self, pos: QtCore.QPoint) -> None:
        index = self.indexAt(pos)
        if not index.isValid():
            return
        menu = QtWidgets.QMenu(self)
        act_disable = menu.addAction("Toggle Disable (D)")
        act_delete = menu.addAction("Delete Selected (Del)")
        chosen = menu.exec(self.viewport().mapToGlobal(pos))
        if chosen == act_disable:
            self.disableRequested.emit()
        elif chosen == act_delete:
            self.deleteRequested.emit()

    def buildTree(self, root: Optional[Node]) -> None:
        self.source_model.clear()
        self._scene_map = {}
        if root is None:
            return

        def build(node: Node, parent: QtGui.QStandardItem) -> None:
            item = NodeItem(node)
            self._scene_map[node.path()] = item
            parent.appendRow(item)
            for child in node.children():
                build(child, item)

        build(root, self.source_model.invisibleRootItem())
        self.expandAll()

    def itemFromPath(self, path: str) -> Union[NodeItem, None]:
        return self._scene_map.get(path)


class OutlinerWidget(QtWidgets.QWidget):
    """Outliner widget."""

    nodesSelected = QtCore.Signal(object)
    nodesDeSelected = QtCore.Signal(object)
    navigated = QtCore.Signal(object)
    deleteRequested = QtCore.Signal()
    disableRequested = QtCore.Signal()

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__(parent)
        self._selection_blocked = False

        self._search_lineedit = QtWidgets.QLineEdit()
        self._view = TreeView(self)

        font = QtGui.QFont()
        font.setPointSize(13)
        self._search_lineedit.setFont(font)
        self._search_lineedit.setPlaceholderText("Search nodes...")

        self._view.header().setVisible(False)
        self._view.setAlternatingRowColors(True)

        layout = QtWidgets.QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._search_lineedit)
        layout.addWidget(self._view)
        self.setLayout(layout)

        self._search_lineedit.textChanged.connect(self._updateFilterCallback)
        self._view.selectionModel().selectionChanged.connect(self._selectionCallback)
        self._view.doubleClicked.connect(self._navigateCallback)
        self._view.deleteRequested.connect(self.deleteRequested.emit)
        self._view.disableRequested.connect(self.disableRequested.emit)

        self.buildTree = self._view.buildTree

    def _navigateCallback(self, index: QtCore.QModelIndex) -> None:
        self.navigated.emit(index.data(NodePathRole))

    def _selectionCallback(
        self,
        selected: QtCore.QItemSelection,
        deselected: QtCore.QItemSelection,
    ) -> None:
        if self._selection_blocked:
            return
        self._selection_blocked = True
        self.nodesSelected.emit(
            [index.data(NodePathRole) for index in selected.indexes() if index.data(NodePathRole)]
        )
        self.nodesDeSelected.emit(
            [index.data(NodePathRole) for index in deselected.indexes() if index.data(NodePathRole)]
        )
        self._selection_blocked = False

    def _updateFilterCallback(self) -> None:
        text = self._search_lineedit.text()
        if text:
            try:
                pattern = re.compile(text, flags=re.IGNORECASE)
            except re.error:
                pattern = re.compile(re.escape(text), flags=re.IGNORECASE)
        else:
            pattern = None
        self._view.filter_model.setFilter(pattern)
        self._view.expandAll()

    def selectNodes(self, nodePaths: List[str]) -> None:
        self._selection_blocked = True
        nodes = filter(None, [self._view.itemFromPath(path) for path in nodePaths])
        indices = [
            self._view.filter_model.mapFromSource(node.index()) for node in nodes
        ]
        self._view.selectionModel().clear()
        for index in indices:
            self._view.selectionModel().select(index, QtCore.QItemSelectionModel.Select)
        self._selection_blocked = False
