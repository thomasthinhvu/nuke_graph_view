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

from dataclasses import dataclass
import math
import os
from typing import Dict, List, Optional, Set, Tuple, Type, Union

import networkx as nx

from nkview import constants
from nkview.qt import QtCore, QtGui, QtWidgets, line_intersects
from nuke_parser.doctor import findExpressionReferences
from nuke_parser.parser import Node, ROOT_NODE_CLASSES, wouldCreateCycle
from nuke_parser.stack import Stack

SCALE = 80
EDGE_LENGTH_MIN = 0.1
ARROW_SIZE_CONNECTED = 7
ARROW_HEAD_ANGLE = (3 * math.pi) / 15

MULTI_INPUT_CLASSES = frozenset(
    {
        "Merge2",
        "MergeExpression",
        "ChannelMerge",
        "Keymix",
        "Copy",
        "Switch",
        "Dissolve",
        "ContactSheet",
        "AppendClip",
        "Scene",
        "ScanlineRender",
        "Viewer",
        "Group",
    }
)


def polygonToLines(polygon: QtGui.QPolygonF) -> List[QtCore.QLineF]:
    lines = []
    for i in range(polygon.size()):
        lines.append(
            QtCore.QLineF(
                polygon[i],
                polygon[(i + 1) % polygon.size()],
            )
        )
    return lines


def defaultNodeColor(class_: str) -> QtGui.QColor:
    name = constants.NUKE_NODE_COLORS.get(class_, "#a3a3a3")
    return QtGui.QColor(name)


@dataclass()
class Shape:
    polygon: QtGui.QPolygonF
    outline: QtGui.QPainterPath
    selected: QtGui.QPolygonF


def _createShape(points: Tuple[Tuple[float, float], ...], scale: float = 1.0) -> Shape:
    outline = QtGui.QPolygonF()
    selected = QtGui.QPolygonF()

    for p in [QtCore.QPointF(p[0] * SCALE, p[1] * (SCALE * scale)) for p in points]:
        outline.append(p)
        selected.append(p)

    outline_path = QtGui.QPainterPath()
    outline_path.addPolygon(outline)
    outline_path.closeSubpath()
    center = outline.boundingRect().center()

    tf = QtGui.QTransform()
    tf.scale(0.9, 0.9)
    selected = tf.map(selected)

    offset = center - selected.boundingRect().center()
    selected.translate(offset.x(), offset.y())

    return Shape(outline, outline_path, selected)


def shapeFromClass(node: Node, scale: float = 1.0) -> Shape:
    if node.isGizmo():
        return _createShape(constants.GIZMO_SHAPE, scale)

    class_name = node.Class()
    if class_name in ("Scene", "GeoScene", "Camera3", "Camera4"):
        return _createShape(constants.SCENE_3D_SHAPE)
    if class_name in ("CameraTrackerPointCloud", "ModelBuilder"):
        return _createShape(constants.GEO_SHAPE, scale)
    if class_name in ("Viewer", "Switch"):
        return _createShape(constants.VIEWER_SHAPE, scale)
    if class_name == "Read":
        return _createShape(constants.READ_SHAPE)
    if class_name == "Group":
        return _createShape(constants.GROUP_SHAPE, scale)
    if class_name == "Output":
        return _createShape(constants.OUTPUT_SHAPE, scale)
    if class_name == "Input":
        return _createShape(constants.INPUT_SHAPE, scale)
    if class_name == "Dot":
        return _createShape(constants.DOT_SHAPE)
    return _createShape(constants.BASE_SHAPE, scale)


def nukeColorToRgb(num: object) -> QtGui.QColor:
    """Convert Nuke 32-bit hex (e.g. 0x2f71ffff) to QColor safely."""
    try:
        hex_value = int(str(num), 16)
        red = (hex_value >> 24) & 0xFF
        green = (hex_value >> 16) & 0xFF
        blue = (hex_value >> 8) & 0xFF
        return QtGui.QColor(red, green, blue)
    except (ValueError, TypeError):
        return QtGui.QColor(130, 130, 130)


def rgbToNukeColor(color: QtGui.QColor) -> str:
    """Convert QColor to Nuke 32-bit hex string `0xrrggbbff`."""
    val = (
        (color.red() << 24)
        | (color.green() << 16)
        | (color.blue() << 8)
        | 0xFF
    )
    return f"0x{val:08x}"


def niceInputName(index: int, Class: str, total_inputs: int = 0) -> str:
    """Return Nuke-accurate input label for an input slot index."""
    if Class in ("Merge2", "MergeExpression", "ChannelMerge", "Copy"):
        if index == 0:
            return "B"
        if index == 1:
            return "A"
        if index == 2:
            return "mask"
        return f"A{index - 1}"
    if Class == "Keymix":
        return ("B", "A", "mask")[index] if index < 3 else str(index)
    if Class in ("Switch", "Dissolve", "Scene", "Viewer", "ContactSheet", "AppendClip", "Group"):
        return str(index)
    return str(index + 1)


class PortItem(QtWidgets.QGraphicsEllipseItem):
    """Interactive input/output port handle on a DagNode."""

    RADIUS = 4.5

    def __init__(
        self,
        parent_node: DagNode,
        port_type: str,
        index: int = 0,
        is_add_port: bool = False,
    ):
        r = self.RADIUS
        super().__init__(-r, -r, r * 2, r * 2, parent_node)
        self.parent_node = parent_node
        self.port_type = port_type  # "in" or "out"
        self.index = index
        self.is_add_port = is_add_port
        self._hovered = False

        self.setAcceptHoverEvents(True)
        self.setZValue(2.0)
        self.setCursor(QtCore.Qt.CrossCursor)
        self._updateAppearance()

    def _updateAppearance(self) -> None:
        if self.is_add_port:
            base = QtGui.QColor(110, 180, 110)
            tip = "Drag wire here to add a new input slot"
        elif self.port_type == "out":
            base = QtGui.QColor(220, 190, 90)
            tip = f"Output of {self.parent_node.nk_node.name()} (drag to connect)"
        else:
            label = niceInputName(self.index, self.parent_node.nk_node.Class())
            base = QtGui.QColor(140, 175, 220)
            tip = f"Input {self.index} ({label})"

        self.setToolTip(tip)
        if self._hovered:
            self.setBrush(constants.SELECTED_COLOR)
            self.setPen(QtGui.QPen(QtCore.Qt.white, 1.5))
        else:
            self.setBrush(base)
            self.setPen(QtGui.QPen(QtCore.Qt.black, 1.0))

    def hoverEnterEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        self._hovered = True
        self._updateAppearance()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        self._hovered = False
        self._updateAppearance()
        super().hoverLeaveEvent(event)

    def sceneCenter(self) -> QtCore.QPointF:
        return self.mapToScene(QtCore.QPointF(0.0, 0.0))

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().paint(painter, option, widget)
        if self.is_add_port:
            painter.save()
            painter.setPen(QtGui.QPen(QtCore.Qt.black, 1.2))
            painter.drawLine(QtCore.QPointF(-2, 0), QtCore.QPointF(2, 0))
            painter.drawLine(QtCore.QPointF(0, -2), QtCore.QPointF(0, 2))
            painter.restore()


class TempConnectionLine(QtWidgets.QGraphicsLineItem):
    """Temporary dashed preview wire shown while dragging a new connection."""

    def __init__(self, start_pos: QtCore.QPointF):
        super().__init__(QtCore.QLineF(start_pos, start_pos))
        self.setZValue(5.0)
        self._valid = True
        self.setValid(True)

    def setValid(self, valid: bool) -> None:
        self._valid = valid
        color = QtGui.QColor(120, 220, 120) if valid else QtGui.QColor(235, 80, 80)
        pen = QtGui.QPen(color, 2.5, QtCore.Qt.DashLine)
        self.setPen(pen)

    def updateEnd(self, end_pos: QtCore.QPointF) -> None:
        line = self.line()
        line.setP2(end_pos)
        self.setLine(line)


class ConnectionLine(QtWidgets.QGraphicsLineItem):
    """Interactive selectable connection wire between source and target DagNodes."""

    def __init__(
        self,
        input_index: int,
        input_name: str,
        source: DagNode,
        target: DagNode,
        dash_line: bool = False,
    ):
        super().__init__()
        self.input_index = input_index
        self.input_name = input_name
        self.source = source
        self.target = target
        self._dash_line = dash_line
        self._hovered = False

        self.arrow_head = QtGui.QPolygonF()
        self.text_pos = QtCore.QPointF()

        self.setZValue(0.8)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)

        source.registerLine(self)
        target.registerLine(self)
        self.updateGeometry()

    def detach(self) -> None:
        self.source.unregisterLine(self)
        self.target.unregisterLine(self)

    def hoverEnterEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def updateGeometry(self) -> None:
        self.prepareGeometryChange()
        src_center = self.source.center()
        tgt_center = self.target.center()
        line = QtCore.QLineF(tgt_center, src_center)

        polygon = self.mapFromItem(self.target, self.target._shape_cls.polygon)
        for edge in polygonToLines(polygon):
            intersect_type, point = line_intersects(edge, line)
            if intersect_type == QtCore.QLineF.BoundedIntersection:
                line = QtCore.QLineF(point, src_center)
                break

        length = max(EDGE_LENGTH_MIN, line.length())
        cos_a = max(-1.0, min(1.0, line.dx() / length))
        a = math.acos(cos_a)
        if line.dy() < 0:
            a = 2 * math.pi - a

        arrow_size = ARROW_SIZE_CONNECTED * 2
        arrow_p1 = line.p1() + QtCore.QPointF(
            math.cos(a + ARROW_HEAD_ANGLE / 2) * arrow_size,
            math.sin(a + ARROW_HEAD_ANGLE / 2) * arrow_size,
        )
        arrow_p2 = line.p1() + QtCore.QPointF(
            math.cos(a - ARROW_HEAD_ANGLE / 2) * arrow_size,
            math.sin(a - ARROW_HEAD_ANGLE / 2) * arrow_size,
        )

        self.text_pos = line.p1() + QtCore.QPointF(
            math.cos(a) * arrow_size,
            math.sin(a) * arrow_size,
        )

        self.arrow_head = QtGui.QPolygonF([line.p1(), arrow_p1, arrow_p2])

        line_with_offset = QtCore.QLineF(line.p2(), line.p1())
        if line_with_offset.length() > ARROW_SIZE_CONNECTED:
            line_with_offset.setLength(line_with_offset.length() - ARROW_SIZE_CONNECTED)
        self.setLine(QtCore.QLineF(line_with_offset.p2(), line_with_offset.p1()))

    def shape(self) -> QtGui.QPainterPath:
        path = QtGui.QPainterPath()
        path.moveTo(self.line().p1())
        path.lineTo(self.line().p2())
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(12.0)
        return stroker.createStroke(path)

    def boundingRect(self) -> QtCore.QRectF:
        rect = super().boundingRect().united(self.arrow_head.boundingRect())
        return rect.adjusted(-16, -16, 16, 16)

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        painter.save()

        if self.isSelected():
            line_color = constants.SELECTED_COLOR
        elif self._hovered:
            line_color = QtGui.QColor(220, 220, 220)
        else:
            line_color = QtGui.QColor(15, 15, 15)

        pen = QtGui.QPen(line_color)
        pen.setWidth(3 if not self.isSelected() else 4)
        if self._dash_line:
            pen.setStyle(QtCore.Qt.DashLine)
            pen.setDashPattern([2, 3])

        painter.setPen(pen)
        painter.drawLine(self.line())

        lod = option.levelOfDetailFromTransform(painter.worldTransform())
        if lod >= 0.3:
            head_path = QtGui.QPainterPath()
            head_path.addPolygon(self.arrow_head)
            head_path.closeSubpath()
            painter.fillPath(head_path, QtGui.QBrush(line_color))

            if self.target.nk_node.Class() != "Dot":
                fm = QtGui.QFontMetricsF(painter.font())
                w = max(12.0, fm.horizontalAdvance(self.input_name) + 4.0)
                input_text_rect = QtCore.QRectF(0.0, 0.0, w, fm.height())
                input_text_rect.moveCenter(self.text_pos)
                painter.setPen(QtCore.Qt.white)
                painter.drawText(
                    input_text_rect,
                    QtCore.Qt.AlignVCenter | QtCore.Qt.AlignHCenter,
                    self.input_name,
                )

        painter.restore()


class CloneLine(QtWidgets.QGraphicsLineItem):
    """Orange line connecting a cloned node to its source node."""

    def __init__(self, clone_node: DagNode, source_node: DagNode):
        super().__init__()
        self.clone_node = clone_node
        self.source_node = source_node
        self.setZValue(0.6)
        self.setPen(QtGui.QPen(QtGui.QColor(211, 110, 75), 2))
        clone_node.registerLine(self)
        source_node.registerLine(self)
        self.updateGeometry()

    def detach(self) -> None:
        self.clone_node.unregisterLine(self)
        self.source_node.unregisterLine(self)

    def updateGeometry(self) -> None:
        self.setLine(QtCore.QLineF(self.clone_node.center(), self.source_node.center()))


class ExpressionLine(QtWidgets.QGraphicsLineItem):
    """Dashed cyan-green line representing a TCL expression reference between nodes."""

    def __init__(self, source_node: DagNode, consumer_node: DagNode):
        super().__init__()
        self.source_node = source_node
        self.consumer_node = consumer_node
        self.setZValue(0.55)
        pen = QtGui.QPen(QtGui.QColor(72, 199, 142, 200), 1.6, QtCore.Qt.DashDotLine)
        self.setPen(pen)
        self.setToolTip(
            f"Expression: {consumer_node.nk_node.name()} references {source_node.nk_node.name()}"
        )
        source_node.registerLine(self)
        consumer_node.registerLine(self)
        self.updateGeometry()

    def detach(self) -> None:
        self.source_node.unregisterLine(self)
        self.consumer_node.unregisterLine(self)

    def updateGeometry(self) -> None:
        self.setLine(QtCore.QLineF(self.source_node.center(), self.consumer_node.center()))


class StickyNoteNode(QtWidgets.QGraphicsRectItem):
    """Class representing sticky note."""

    def __init__(self, nk_node: Node):
        super().__init__()
        self.nk_node = nk_node
        self._drag_start_pos: Optional[QtCore.QPointF] = None

        self.setFlags(
            QtWidgets.QGraphicsItem.ItemIsSelectable
            | QtWidgets.QGraphicsItem.ItemIsMovable
            | QtWidgets.QGraphicsItem.ItemSendsGeometryChanges
        )
        self.syncFromNode()
        self.setBrush(QtGui.QColor(204, 205, 118))
        self.setZValue(0.7)

    def syncFromNode(self) -> None:
        self.setPos(
            QtCore.QPointF(
                float(self.nk_node.xpos() or 0),
                float(self.nk_node.ypos() or 0),
            )
        )
        font = QtGui.QFont()
        font.setPointSizeF(float(self.nk_node.knob("note_font_size", 14) or 14))
        fm = QtGui.QFontMetrics(font)
        text = str(self.nk_node.knob("label") or "")
        lines = text.split("\n") if text else [""]
        width = max([100] + [fm.horizontalAdvance(line) for line in lines])
        height = max(28, fm.height() * len(lines))
        self.setRect(QtCore.QRectF(0.0, 0.0, float(width + 12), float(height + 6)))

    def center(self) -> QtCore.QPointF:
        return self.pos() + self.rect().center()

    def itemChange(self, change: QtWidgets.QGraphicsItem.GraphicsItemChange, value):
        if change == QtWidgets.QGraphicsItem.ItemPositionHasChanged and self.scene():
            pos = self.pos()
            self.nk_node._knobs["xpos"] = int(round(pos.x()))
            self.nk_node._knobs["ypos"] = int(round(pos.y()))
        return super().itemChange(change, value)

    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        self._drag_start_pos = self.pos()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        self._enclosed_items = []
        self._last_backdrop_pos = None
        scene = self.scene()
        if isinstance(scene, NkScene) and self._drag_start_pos is not None:
            scene.notifyItemsMoved(self._drag_start_pos)
        self._drag_start_pos = None

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().paint(painter, option, widget)
        painter.save()
        font = QtGui.QFont()
        font.setPointSizeF(float(self.nk_node.knob("note_font_size", 14) or 14))
        painter.setFont(font)
        painter.setPen(QtCore.Qt.black)
        painter.drawText(
            self.rect().adjusted(4, 2, -4, -2),
            QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop,
            str(self.nk_node.knob("label") or ""),
        )
        painter.restore()


class BackdropNode(QtWidgets.QGraphicsRectItem):
    """Class representing backdrop node with drag and corner resize support."""

    _RESIZE_HANDLE = 14.0

    def __init__(self, nk_node: Node):
        super().__init__()
        self.nk_node = nk_node
        self._drag_start_pos: Optional[QtCore.QPointF] = None
        self._resizing = False
        self._resize_start_rect: Optional[QtCore.QRectF] = None
        self._enclosed_items: List[QtWidgets.QGraphicsItem] = []
        self._last_backdrop_pos: Optional[QtCore.QPointF] = None

        self.setFlags(
            QtWidgets.QGraphicsItem.ItemIsSelectable
            | QtWidgets.QGraphicsItem.ItemIsMovable
            | QtWidgets.QGraphicsItem.ItemSendsGeometryChanges
        )
        self.syncFromNode()

    def syncFromNode(self) -> None:
        self.setPos(
            QtCore.QPointF(
                float(self.nk_node.xpos() or 0),
                float(self.nk_node.ypos() or 0),
            )
        )
        w = max(80.0, float(self.nk_node.knob("bdwidth", 200) or 200))
        h = max(60.0, float(self.nk_node.knob("bdheight", 150) or 150))
        self.setRect(QtCore.QRectF(0.0, 0.0, w, h))
        z_value = float(self.nk_node.knob("z_order") or 0) / 1000.0
        self.setZValue(z_value)
        color_text = self.nk_node.knob("tile_color")
        self.setBrush(
            nukeColorToRgb(color_text) if color_text else QtGui.QColor(130, 130, 130)
        )

    def center(self) -> QtCore.QPointF:
        return self.pos() + self.rect().center()

    def _inResizeZone(self, local_pos: QtCore.QPointF) -> bool:
        r = self.rect()
        return (
            local_pos.x() >= r.right() - self._RESIZE_HANDLE
            and local_pos.y() >= r.bottom() - self._RESIZE_HANDLE
        )

    def itemChange(self, change: QtWidgets.QGraphicsItem.GraphicsItemChange, value):
        if change == QtWidgets.QGraphicsItem.ItemPositionHasChanged and self.scene():
            pos = self.pos()
            self.nk_node._knobs["xpos"] = int(round(pos.x()))
            self.nk_node._knobs["ypos"] = int(round(pos.y()))
            if self._last_backdrop_pos is not None and self._enclosed_items:
                delta = pos - self._last_backdrop_pos
                for child_item in self._enclosed_items:
                    if not child_item.isSelected():
                        child_item.setPos(child_item.pos() + delta)
            self._last_backdrop_pos = pos
        return super().itemChange(change, value)

    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if (
            event.button() == QtCore.Qt.LeftButton
            and self._inResizeZone(event.pos())
        ):
            self._resizing = True
            self._resize_start_rect = QtCore.QRectF(self.rect())
            event.accept()
            return
        self._drag_start_pos = self.pos()
        self._last_backdrop_pos = self.pos()
        self._enclosed_items = []
        if not (event.modifiers() & QtCore.Qt.AltModifier) and self.scene():
            my_rect = self.sceneBoundingRect()
            for item in self.scene().items():
                if item is self or not hasattr(item, "nk_node"):
                    continue
                if hasattr(item, "center") and my_rect.contains(item.center()):
                    self._enclosed_items.append(item)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self._resizing and self._resize_start_rect is not None:
            new_w = max(80.0, event.pos().x())
            new_h = max(60.0, event.pos().y())
            self.setRect(QtCore.QRectF(0.0, 0.0, new_w, new_h))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self._resizing and self._resize_start_rect is not None:
            self._resizing = False
            scene = self.scene()
            if isinstance(scene, NkScene):
                scene.notifyBackdropResized(
                    self.nk_node,
                    (
                        int(round(self._resize_start_rect.width())),
                        int(round(self._resize_start_rect.height())),
                    ),
                    (
                        int(round(self.rect().width())),
                        int(round(self.rect().height())),
                    ),
                )
            self._resize_start_rect = None
            event.accept()
            return

        super().mouseReleaseEvent(event)
        self._enclosed_items = []
        self._last_backdrop_pos = None
        scene = self.scene()
        if isinstance(scene, NkScene) and self._drag_start_pos is not None:
            scene.notifyItemsMoved(self._drag_start_pos)
        self._drag_start_pos = None

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().paint(painter, option, widget)

        offset = 20
        name_rect = QtCore.QRectF(self.rect())
        name_rect.setTop(name_rect.top() + 3)
        name_rect.setLeft(name_rect.left() + offset)
        name_rect.setRight(name_rect.right() - offset)
        name_rect.setBottom(name_rect.top() + offset)

        color = self.brush().color()
        painter.fillRect(name_rect, color.lighter(118))
        painter.drawText(
            name_rect,
            QtCore.Qt.AlignHCenter | QtCore.Qt.AlignVCenter,
            self.nk_node.nodeName(),
        )

        top_left = self.rect().topLeft() + QtCore.QPointF(1, 1)
        top_right = self.rect().topRight() + QtCore.QPointF(-1, 1)
        bottom_right = self.rect().bottomRight() + QtCore.QPointF(-1, -1)
        bottom_left = self.rect().bottomLeft() + QtCore.QPointF(1, -1)
        polys = (
            [top_left, top_left + QtCore.QPointF(offset, 0), top_left + QtCore.QPointF(0, offset)],
            [top_right, top_right + QtCore.QPointF(0, offset), top_right + QtCore.QPointF(-offset, 0)],
            [bottom_right, bottom_right + QtCore.QPointF(-offset, 0), bottom_right + QtCore.QPointF(0, -offset)],
            [bottom_left, bottom_left + QtCore.QPointF(0, -offset), bottom_left + QtCore.QPointF(offset, 0)],
        )
        painter.save()
        painter.setBrush(color.lighter(130))
        painter.setPen(QtCore.Qt.NoPen)
        for points in polys:
            painter.drawPolygon(QtGui.QPolygonF(points))
        painter.restore()

        font = QtGui.QFont()
        font.setPointSizeF(float(self.nk_node.knob("note_font_size", 14) or 14) * 0.5)
        painter.save()
        painter.setFont(font)
        draw_rect = QtCore.QRectF(self.rect())
        draw_rect.setLeft(draw_rect.left() + 10)
        draw_rect.setTop(name_rect.bottom())
        draw_rect.setRight(draw_rect.right() - 10)
        text_color = QtCore.Qt.white if color.lightness() < 80 else QtCore.Qt.black
        painter.setPen(text_color)
        painter.drawText(
            draw_rect,
            QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop | QtCore.Qt.TextWordWrap,
            str(self.nk_node.knob("label") or ""),
        )
        painter.restore()


class DagNode(QtWidgets.QGraphicsItem):
    """Interactive Nuke DAG node with movable drag, input/output ports, and live wire updates."""

    def __init__(self, nk_node: Node):
        super().__init__()
        self.nk_node = nk_node
        self._shape_cls = shapeFromClass(nk_node)
        self._connected_lines: List[Union[ConnectionLine, CloneLine, ExpressionLine]] = []
        self._drag_start_pos: Optional[QtCore.QPointF] = None
        self.diff_status: Optional[str] = None  # "added", "modified", or None

        self.input_ports: List[PortItem] = []
        self.output_port: Optional[PortItem] = None
        self.add_port: Optional[PortItem] = None

        if nk_node.Class() not in ROOT_NODE_CLASSES:
            self.setZValue(1.0)
            self.setFlags(
                QtWidgets.QGraphicsItem.ItemIsSelectable
                | QtWidgets.QGraphicsItem.ItemIsMovable
                | QtWidgets.QGraphicsItem.ItemSendsGeometryChanges
            )
            self.syncFromNode()

    def registerLine(self, line: Union[ConnectionLine, CloneLine]) -> None:
        if line not in self._connected_lines:
            self._connected_lines.append(line)

    def unregisterLine(self, line: Union[ConnectionLine, CloneLine]) -> None:
        if line in self._connected_lines:
            self._connected_lines.remove(line)

    def syncFromNode(self) -> None:
        if self.nk_node.Class() not in ROOT_NODE_CLASSES:
            self.setPos(
                QtCore.QPointF(
                    float(self.nk_node.xpos() or 0),
                    float(self.nk_node.ypos() or 0),
                )
            )
        hex_color = self.nk_node.knob("tile_color")
        self.node_color = (
            nukeColorToRgb(hex_color)
            if hex_color
            else defaultNodeColor(self.nk_node.Class())
        )
        self.rebuildPorts()
        self.update()

    def rebuildPorts(self) -> None:
        """Create/position interactive input and output ports along node edges."""
        for p in self.input_ports:
            if p.scene():
                p.scene().removeItem(p)
            p.setParentItem(None)
        self.input_ports.clear()

        if self.output_port is not None:
            if self.output_port.scene():
                self.output_port.scene().removeItem(self.output_port)
            self.output_port.setParentItem(None)
            self.output_port = None

        if self.add_port is not None:
            if self.add_port.scene():
                self.add_port.scene().removeItem(self.add_port)
            self.add_port.setParentItem(None)
            self.add_port = None

        if self.nk_node.Class() in ROOT_NODE_CLASSES:
            return

        rect = self._shape_cls.polygon.boundingRect()
        slot_count = self.nk_node.inputCount()
        supports_extra = self.nk_node.Class() in MULTI_INPUT_CLASSES
        total_top = slot_count + (1 if supports_extra else 0)

        if total_top > 0:
            for idx in range(slot_count):
                port = PortItem(self, "in", index=idx)
                frac = (idx + 1) / (total_top + 1)
                port.setPos(rect.left() + rect.width() * frac, rect.top())
                self.input_ports.append(port)
            if supports_extra:
                add_p = PortItem(self, "in", index=slot_count, is_add_port=True)
                frac = (slot_count + 1) / (total_top + 1)
                add_p.setPos(rect.left() + rect.width() * frac, rect.top())
                self.add_port = add_p

        if self.nk_node.Class() != "Output":
            out_p = PortItem(self, "out", index=0)
            out_p.setPos(rect.center().x(), rect.bottom())
            self.output_port = out_p

    def nodeText(self) -> str:
        return self.nk_node.name()

    def nodeShapePointsInWorldSpace(self) -> List[QtCore.QPointF]:
        return [self.pos() + point for point in self._shape_cls.polygon]

    def boundingRect(self) -> QtCore.QRectF:
        font = QtGui.QFont()
        fm = QtGui.QFontMetrics(font)
        width = fm.horizontalAdvance(self.nodeText())
        rect = self._shape_cls.polygon.boundingRect()
        if width > rect.width():
            delta = (width - rect.width()) / 2.0
            rect.setLeft(rect.left() - delta)
            rect.setRight(rect.right() + delta)
        return rect.adjusted(-6, -6, 6, 6)

    def shape(self) -> QtGui.QPainterPath:
        return self._shape_cls.outline

    def center(self) -> QtCore.QPointF:
        return self.pos() + self._shape_cls.polygon.boundingRect().center()

    def itemChange(self, change: QtWidgets.QGraphicsItem.GraphicsItemChange, value):
        if change == QtWidgets.QGraphicsItem.ItemPositionChange and self.scene():
            scene = self.scene()
            if isinstance(scene, NkScene) and scene.snap_to_grid:
                gs = scene.grid_size
                return QtCore.QPointF(
                    round(value.x() / gs) * gs,
                    round(value.y() / gs) * gs,
                )
        if change == QtWidgets.QGraphicsItem.ItemPositionHasChanged and self.scene():
            pos = self.pos()
            self.nk_node._knobs["xpos"] = int(round(pos.x()))
            self.nk_node._knobs["ypos"] = int(round(pos.y()))
            for line in list(self._connected_lines):
                line.updateGeometry()
        return super().itemChange(change, value)

    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        self._drag_start_pos = self.pos()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        scene = self.scene()
        if isinstance(scene, NkScene) and self._drag_start_pos is not None:
            moved = self.pos() != self._drag_start_pos
            scene.notifyItemsMoved(self._drag_start_pos)
            if (
                moved
                and self.nk_node.inputCount() >= 1
                and self.nk_node.input(0) is None
                and not self.nk_node.outputs()
            ):
                for item in scene.items(self.center()):
                    if (
                        isinstance(item, ConnectionLine)
                        and item.source is not self
                        and item.target is not self
                    ):
                        scene.nodeDroppedOnWire.emit(self.nk_node, item)
                        break
        self._drag_start_pos = None

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        painter.save()
        painter.setPen(QtGui.QPen(QtCore.Qt.black, 1))

        m_gradient = QtGui.QLinearGradient(
            0, 0, 0, self._shape_cls.polygon.boundingRect().height()
        )
        m_gradient.setColorAt(0.0, self.node_color.lighter(150))
        m_gradient.setColorAt(0.5, self.node_color)
        m_gradient.setColorAt(1.0, self.node_color.lighter(70))

        painter.setBrush(m_gradient)
        painter.drawPolygon(self._shape_cls.polygon)

        if self.isSelected():
            painter.save()
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(constants.SELECTED_COLOR)
            painter.drawPolygon(self._shape_cls.selected)
            painter.restore()

        if self.diff_status in ("added", "modified"):
            painter.save()
            diff_col = (
                QtGui.QColor(74, 222, 128)
                if self.diff_status == "added"
                else QtGui.QColor(250, 204, 21)
            )
            painter.setPen(QtGui.QPen(diff_col, 2.5))
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawPolygon(self._shape_cls.polygon)
            painter.restore()

        lod = option.levelOfDetailFromTransform(painter.worldTransform())
        if lod < 0.28:
            painter.restore()
            return

        if self.nk_node.disable():
            painter.save()
            painter.setPen(QtGui.QPen(QtGui.QColor(220, 40, 40), 3))
            rect = self._shape_cls.polygon.boundingRect()
            painter.drawLines(
                [
                    QtCore.QLineF(rect.topLeft(), rect.bottomRight()),
                    QtCore.QLineF(rect.topRight(), rect.bottomLeft()),
                ]
            )
            painter.restore()

        if self.nk_node.isClone():
            top_left = self._shape_cls.polygon.boundingRect().topLeft()
            text_rect = QtCore.QRectF(top_left, top_left + QtCore.QPointF(10, 10))
            painter.save()
            painter.setPen(QtGui.QPen(QtCore.Qt.black, 1))
            font = QtGui.QFont()
            font.setPixelSize(9)
            painter.setFont(font)
            painter.setBrush(QtGui.QColor(208, 112, 80))
            painter.drawEllipse(text_rect)
            painter.setPen(QtCore.Qt.white)
            painter.drawText(
                text_rect, QtCore.Qt.AlignHCenter | QtCore.Qt.AlignVCenter, "c"
            )
            painter.restore()

        if self.nk_node.Class() != "Dot":
            text_rect = QtCore.QRectF(self._shape_cls.polygon.boundingRect())
            text_rect.setTop(text_rect.top() + 2)
            vlayout = (
                QtCore.Qt.AlignBottom
                if self.nk_node.Class() == "Read"
                else QtCore.Qt.AlignVCenter
            )
            text_color = (
                QtCore.Qt.white
                if self.node_color.lightness() < 100
                else QtCore.Qt.black
            )
            painter.setPen(text_color)
            font = QtGui.QFont()
            font.setPointSizeF(
                max(5.0, float(self.nk_node.knob("note_font_size", 10) or 10) * 0.5)
            )
            painter.setFont(font)
            painter.drawText(
                text_rect,
                QtCore.Qt.AlignHCenter | vlayout,
                self.nodeText(),
            )
            sub_text = ""
            if self.nk_node.Class() in ("Read", "Write", "DeepRead", "DeepWrite", "ReadGeo2"):
                file_val = str(self.nk_node.knob("file") or "")
                if file_val:
                    sub_text = os.path.basename(file_val.replace("\\", "/"))
            elif self.nk_node.knob("label"):
                sub_text = str(self.nk_node.knob("label")).splitlines()[0][:24]

            if sub_text and lod >= 0.55:
                sub_font = QtGui.QFont()
                sub_font.setPointSizeF(5.5)
                painter.setFont(sub_font)
                painter.setPen(QtGui.QColor(210, 210, 210))
                sub_rect = QtCore.QRectF(
                    text_rect.left() - 20,
                    self._shape_cls.polygon.boundingRect().bottom() + 1,
                    text_rect.width() + 40,
                    12,
                )
                painter.drawText(
                    sub_rect,
                    QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop,
                    sub_text,
                )
        painter.restore()


class GroupNode(DagNode):
    """Group/Root node holding a child NkScene."""

    def __init__(self, nk_node: Node, scene_map: Dict[str, DagNode]):
        super().__init__(nk_node)
        scene_map[nk_node.path()] = self
        self._scene = NkScene(nk_node, scene_map, self)
        self._viewport_rect: Optional[QtCore.QRectF] = None

    def viewportRect(self) -> Optional[QtCore.QRectF]:
        return self._viewport_rect

    def setViewportRect(self, rect: QtCore.QRectF) -> None:
        self._viewport_rect = rect

    def getScene(self) -> NkScene:
        return self._scene

    def name(self) -> str:
        return self.nk_node.nodeName()


GuiNode = Union[DagNode, BackdropNode, StickyNoteNode]


def getNodeClass(node: Node) -> Type[GuiNode]:
    if node.children() or node.Class() in ("Group", "Gizmo", "VariableGroup", "LiveGroup"):
        return GroupNode
    return {
        "StickyNote": StickyNoteNode,
        "BackdropNode": BackdropNode,
    }.get(node.Class(), DagNode)


class NkScene(QtWidgets.QGraphicsScene):
    """Interactive QGraphicsScene for a Nuke container (Root or Group)."""

    nodesMoved = QtCore.Signal(object)  # List[Tuple[Node, Tuple[int, int], Tuple[int, int]]]
    backdropResized = QtCore.Signal(object, object, object)  # node, old_size, new_size
    nodeDroppedOnWire = QtCore.Signal(object, object)  # nk_node, ConnectionLine

    def __init__(self, root: Node, scene_map: Dict[str, DagNode], parent: GroupNode):
        super().__init__()
        self._group_node = parent
        self._scene_map = scene_map
        self._node_map: Dict[Node, GuiNode] = {}
        self._lines: List[Union[ConnectionLine, CloneLine, ExpressionLine]] = []
        self._pre_drag_positions: Dict[Node, Tuple[int, int]] = {}
        self.snap_to_grid: bool = False
        self.grid_size: int = 20

        self._autoLayout(list(root.children()))

        for node in root.children():
            self.addGuiNode(node, rebuild_wires=False)

        self.rebuildConnections()

    def groupNode(self) -> GroupNode:
        return self._group_node

    def guiNodeFor(self, nk_node: Node) -> Optional[GuiNode]:
        return self._node_map.get(nk_node)

    def addGuiNode(self, nk_node: Node, rebuild_wires: bool = True) -> GuiNode:
        cls = getNodeClass(nk_node)
        if issubclass(cls, GroupNode):
            gui_node: GuiNode = cls(nk_node, self._scene_map)
        else:
            gui_node = cls(nk_node)

        self._node_map[nk_node] = gui_node
        self._scene_map[nk_node.path()] = gui_node
        self.addItem(gui_node)
        if rebuild_wires:
            self.rebuildConnections()
        return gui_node

    def removeGuiNode(self, nk_node: Node, rebuild_wires: bool = True) -> None:
        gui_node = self._node_map.pop(nk_node, None)
        if gui_node is None:
            return
        self._scene_map.pop(nk_node.path(), None)
        if gui_node.scene() is self:
            self.removeItem(gui_node)
        if rebuild_wires:
            self.rebuildConnections()

    def refreshSceneMapKeys(self) -> None:
        for nk_node, gui_node in self._node_map.items():
            self._scene_map[nk_node.path()] = gui_node

    def updateNodeVisual(self, nk_node: Node) -> None:
        gui_node = self._node_map.get(nk_node)
        if gui_node is not None:
            gui_node.syncFromNode()
            if isinstance(gui_node, DagNode):
                for line in list(gui_node._connected_lines):
                    line.updateGeometry()

    def rebuildConnections(self) -> None:
        """Clear and rebuild all ConnectionLine and CloneLine items from the model."""
        for line in self._lines:
            line.detach()
            if line.scene() is self:
                self.removeItem(line)
        self._lines.clear()

        for nk_node, gui_node in self._node_map.items():
            if not isinstance(gui_node, DagNode):
                continue
            gui_node.rebuildPorts()
            slots = nk_node.inputSlots()
            for i, src_nk in enumerate(slots):
                if src_nk is None:
                    continue
                src_gui = self._node_map.get(src_nk)
                if not isinstance(src_gui, DagNode):
                    continue
                line = ConnectionLine(
                    i,
                    niceInputName(i, nk_node.Class(), len(slots)),
                    src_gui,
                    gui_node,
                    nk_node.Class() == "Viewer",
                )
                self.addItem(line)
                self._lines.append(line)

            clone_source_nk = nk_node._source_node
            if clone_source_nk and clone_source_nk in self._node_map:
                src_gui = self._node_map[clone_source_nk]
                if isinstance(src_gui, DagNode):
                    cline = CloneLine(gui_node, src_gui)
                    self.addItem(cline)
                    self._lines.append(cline)

        # Expression reference lines.
        name_to_gui = {
            n.name(): g
            for n, g in self._node_map.items()
            if isinstance(g, DagNode) and n.name()
        }
        sibling_names = set(name_to_gui.keys())
        for nk_node, gui_node in self._node_map.items():
            if not isinstance(gui_node, DagNode):
                continue
            for ref_name in findExpressionReferences(nk_node, sibling_names):
                src_gui = name_to_gui.get(ref_name)
                if src_gui is not None and src_gui is not gui_node:
                    eline = ExpressionLine(src_gui, gui_node)
                    self.addItem(eline)
                    self._lines.append(eline)

    def setDiffMap(self, added: Set[str], modified: Set[str]) -> None:
        """Apply visual diff highlight states to nodes in this scene."""
        for nk_node, gui_node in self._node_map.items():
            if isinstance(gui_node, DagNode):
                p = nk_node.path()
                if p in added:
                    gui_node.diff_status = "added"
                elif p in modified:
                    gui_node.diff_status = "modified"
                else:
                    gui_node.diff_status = None
                gui_node.update()
            if isinstance(gui_node, GroupNode):
                gui_node.getScene().setDiffMap(added, modified)

    def captureDragStartPositions(self) -> None:
        self._pre_drag_positions = {
            nk_node: (nk_node.xpos() or 0, nk_node.ypos() or 0)
            for nk_node in self._node_map
        }

    def notifyItemsMoved(self, _primary_start: QtCore.QPointF) -> None:
        if not self._pre_drag_positions:
            return
        moves: List[Tuple[Node, Tuple[int, int], Tuple[int, int]]] = []
        for nk_node, old_pos in self._pre_drag_positions.items():
            new_pos = (nk_node.xpos() or 0, nk_node.ypos() or 0)
            if new_pos != old_pos:
                moves.append((nk_node, old_pos, new_pos))
        self._pre_drag_positions.clear()
        if moves:
            self.nodesMoved.emit(moves)

    def notifyBackdropResized(
        self,
        nk_node: Node,
        old_size: Tuple[int, int],
        new_size: Tuple[int, int],
    ) -> None:
        if old_size != new_size:
            self.backdropResized.emit(nk_node, old_size, new_size)

    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        self.captureDragStartPositions()
        super().mousePressEvent(event)

    @staticmethod
    def _assingLevels(G: nx.DiGraph) -> Dict[int, List[Node]]:
        levels: Dict[Node, int] = {}
        for node in nx.topological_sort(G):
            if node in levels:
                continue
            level = 0
            stack = Stack[Node]()
            stack.push(node)
            while not stack.empty():
                current = stack.pop()
                levels.setdefault(current, level)
                for successor in G.successors(current):
                    if successor not in levels:
                        stack.push(successor)
                        levels[successor] = levels[current] + 1

        level_nodes: Dict[int, List[Node]] = {}
        for node, lvl in levels.items():
            level_nodes.setdefault(lvl, []).append(node)
        return level_nodes

    def _autoLayout(self, nodes: List[Node]) -> None:
        G = nx.DiGraph()
        node_set = set(nodes)
        for node in nodes:
            G.add_node(node)
            for output in node._outputs:
                if output in node_set:
                    G.add_edge(node, output)

        top_nodes = self._findUpstreamNodesToLayoutFrom(G)
        start_x = (
            sum([n.xpos() for n in top_nodes]) // len(top_nodes) if top_nodes else 0
        )
        start_y = (
            sum([n.ypos() for n in top_nodes]) // len(top_nodes) if top_nodes else 0
        )

        level_nodes = self._assingLevels(G)
        for _, nodes_in_level in level_nodes.items():
            sorted_nodes = sorted(
                nodes_in_level,
                key=lambda n: (n.xpos() if n.xpos() is not None else float("inf")),
            )
            nodes_geo = [
                shapeFromClass(node).polygon.boundingRect() for node in sorted_nodes
            ]
            height = max(nodes_geo, key=lambda rect: rect.height()).height()
            h_space = 10
            v_space = 15
            x = start_x + h_space
            for i, node in enumerate(sorted_nodes):
                if node.xpos() is None or node.ypos() is None:
                    node.setXpos(int(round(x)))
                    node.setYpos(int(round(start_y)))
                x += nodes_geo[i].width() + h_space
            start_y += height + v_space

    @staticmethod
    def _findUpstreamNodesToLayoutFrom(G: nx.DiGraph) -> List[Node]:
        nodes_without_position = [
            node for node in G if node.xpos() is None or node.ypos() is None
        ]
        top_nodes: List[Node] = []
        for node in nodes_without_position:
            top_node = None
            visited = set()
            stack = Stack[Node]()
            stack.push(node)
            while not stack.empty():
                current = stack.pop()
                if current in visited:
                    continue
                visited.add(current)
                if not any(current.inputs()):
                    top_node = current
                    break
                for n in filter(None, current.inputs()):
                    stack.push(n)
            if top_node and top_node.xpos() is not None and top_node.ypos() is not None:
                top_nodes.append(top_node)
        return top_nodes
