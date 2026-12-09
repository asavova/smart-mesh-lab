"""Qt presentation of the imported model, without a second CAD parser."""
from math import ceil, cos, radians, sin

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsLineItem, QGraphicsScene, QGraphicsView

from .geometry import DisplayArc, DisplayKind, DisplayLine, DisplayText, Material, Point, Property, Wall

WALL_COLORS = {
    Material.BRICK: "#9b513e",
    Material.CONCRETE: "#394656",
    Material.DRYWALL: "#63829b",
    Material.WOOD: "#a17c43",
}
DISPLAY_COLORS = {
    DisplayKind.DOOR: "#648b92",
    DisplayKind.LABEL: "#334155",
    DisplayKind.FURNITURE: "#9ca9b5",
    DisplayKind.YARD: "#739773",
    DisplayKind.GATE: "#21734b",
    DisplayKind.STAIR_DRAW: "#7c83a1",
}


def scene_point(point: Point) -> QPointF:
    return QPointF(point.x, -point.y)


def plan_point(point: QPointF) -> Point:
    return Point(point.x(), -point.y())


def make_pen(color: str, width: float, dashed: bool = False) -> QPen:
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    if dashed:
        pen.setStyle(Qt.PenStyle.DashLine)
    return pen


class WallItem(QGraphicsLineItem):
    def __init__(self, wall: Wall):
        a, b = scene_point(wall.segment.start), scene_point(wall.segment.end)
        super().__init__(a.x(), a.y(), b.x(), b.y())
        self.wall = wall
        self.setPen(make_pen(WALL_COLORS[wall.material], 0.13))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setZValue(3)
        self.setToolTip(f"{wall.material.value} | {wall.length:.2f} m")

    def shape(self):
        path = QPainterPath(self.line().p1())
        path.lineTo(self.line().p2())
        stroker = QPainterPathStroker()
        stroker.setWidth(0.28)
        return stroker.createStroke(path)

    def boundingRect(self):
        return super().boundingRect().adjusted(-0.15, -0.15, 0.15, 0.15)


class PlanScene(QGraphicsScene):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setBackgroundBrush(QColor("#fbfcfd"))

    def set_property_bounds(self, property_model: Property):
        b = property_model.bounds.padded(1)
        rect = QRectF(b.left, -b.top, b.right - b.left, b.top - b.bottom)
        self.setSceneRect(rect.adjusted(-50, -50, 50, 50))
        return rect

    def draw_floor(self, floor):
        self.clear()
        for item in floor.display:
            self._draw_display(item)
        for point in floor.stairs:
            p = scene_point(point)
            marker = self.addEllipse(p.x() - .14, p.y() - .14, .28, .28,
                                     make_pen("#5e5499", .05), QColor("#e6e1ff"))
            marker.setZValue(2)
            marker.setToolTip("Shared staircase point")
        for wall in floor.walls:
            self.addItem(WallItem(wall))

    def _draw_display(self, item):
        color = DISPLAY_COLORS[item.kind]
        if isinstance(item, DisplayLine):
            a, b = scene_point(item.segment.start), scene_point(item.segment.end)
            width = .08 if item.kind == DisplayKind.GATE else .045
            self.addLine(a.x(), a.y(), b.x(), b.y(),
                         make_pen(color, width, item.kind == DisplayKind.YARD))
        elif isinstance(item, DisplayArc):
            sweep = (item.end_angle - item.start_angle) % 360 or 360
            count = max(8, ceil(sweep / 5))
            path = QPainterPath()
            for index in range(count + 1):
                angle = radians(item.start_angle + sweep * index / count)
                p = scene_point(Point(item.center.x + item.radius * cos(angle),
                                      item.center.y + item.radius * sin(angle)))
                if index == 0:
                    path.moveTo(p)
                else:
                    path.lineTo(p)
            self.addPath(path, make_pen(color, .035))
        elif isinstance(item, DisplayText):
            font = QFont("Sans Serif")
            font.setPointSize(12)
            text = self.addSimpleText(item.text, font)
            text.setBrush(QColor(color))
            height = text.boundingRect().height()
            scale = item.height / height
            text.setScale(scale)
            p = scene_point(item.position)
            text.setPos(p.x(), p.y() - height * scale)
            text.setZValue(1)


class PlanView(QGraphicsView):
    cursor_position = Signal(float, float)
    zoom_changed = Signal(float)

    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setMouseTracking(True)
        self._pan_origin = None
        self._fit_rect = None
        self._base_scale = 1.0
        self.setMinimumSize(420, 300)

    def fit_property(self, rect):
        self._fit_rect = QRectF(rect)
        self.resetTransform()
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.centerOn(rect.center())
        self._base_scale = self.transform().m11()
        self.zoom_changed.emit(1.0)

    def fit_again(self):
        if self._fit_rect is not None:
            self.fit_property(self._fit_rect)

    @property
    def camera(self):
        return self.transform().m11(), self.mapToScene(self.viewport().rect().center())

    def zoom_by(self, factor: float):
        current = self.transform().m11()
        if current <= 0:
            return
        target = min(self._base_scale * 12, max(self._base_scale * .25, current * factor))
        self.scale(target / current, target / current)
        self.zoom_changed.emit(target / self._base_scale)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.zoom_by(1.2 ** (delta / 120))
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_origin = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        position = event.position().toPoint()
        if self._pan_origin is not None:
            delta = position - self._pan_origin
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            self._pan_origin = position
            event.accept()
        else:
            super().mouseMoveEvent(event)
        point = plan_point(self.mapToScene(position))
        self.cursor_position.emit(point.x, point.y)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton and self._pan_origin is not None:
            self._pan_origin = None
            self.viewport().unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)
