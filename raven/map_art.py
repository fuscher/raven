"""Original schematic artwork for the fictional Ashwater Marsh."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsScene

MAP_BOUNDS = QRectF(0, 0, 960, 600)


def draw_terrain(scene: QGraphicsScene) -> None:
    land = scene.addRect(MAP_BOUNDS, Qt.PenStyle.NoPen, QColor("#303c37"))
    land.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape)

    def stroke(path: QPainterPath, color: str, width: float) -> None:
        pen = QPen(QColor(color), width, Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        scene.addPath(path, pen).setParentItem(land)

    grid = QPainterPath()
    for x in range(0, 961, 60):
        grid.moveTo(x, 0)
        grid.lineTo(x, 600)
    for y in range(0, 601, 60):
        grid.moveTo(0, y)
        grid.lineTo(960, y)
    stroke(grid, "#38473f", 1)

    # Closed shapes suggest stands of trees on higher ground.
    for x, y, width, height in ((43, 43, 288, 158), (635, 56, 245, 138),
                                (64, 370, 255, 168), (603, 382, 239, 152)):
        ridge = QPainterPath()
        ridge.moveTo(x, y + height * .55)
        ridge.cubicTo(x + 45, y - 30, x + width * .59, y + 11, x + width, y + 28)
        ridge.cubicTo(x + width + 25, y + height, x + 78, y + height + 22, x, y + height * .55)
        ridge.closeSubpath()
        scene.addPath(ridge, QPen(QColor("#516051"), 2), QColor("#3e4b3f")).setParentItem(land)
        inner = QPainterPath()
        inner.moveTo(x + 24, y + height * .55)
        inner.cubicTo(x + 68, y + 19, x + width * .65, y + 26, x + width - 16, y + 43)
        stroke(inner, "#4d5d4e", 2)
        trees = QPainterPath()
        for offset_x, offset_y in ((58, 65), (82, 88), (101, 59), (145, 76), (190, 65)):
            trees.moveTo(x + offset_x - 4, y + offset_y)
            trees.lineTo(x + offset_x, y + offset_y - 8)
            trees.lineTo(x + offset_x + 4, y + offset_y)
        stroke(trees, "#6b7b60", 2)

    river = QPainterPath()
    river.moveTo(-4, 210)
    river.cubicTo(130, 302, 260, 155, 373, 237)
    river.cubicTo(460, 301, 438, 402, 535, 436)
    river.cubicTo(659, 484, 779, 328, 963, 399)
    stroke(river, "#58675d", 47)
    stroke(river, "#324b51", 40)
    stroke(river, "#3e5b62", 25)

    trail = QPainterPath()
    trail.moveTo(80, 100)
    trail.cubicTo(189, 101, 247, 117, 297, 165)
    trail.quadTo(360, 231, 425, 290)
    trail.cubicTo(513, 365, 594, 299, 690, 270)
    trail.lineTo(830, 162)
    trail.moveTo(425, 290)
    trail.cubicTo(399, 370, 312, 389, 238, 457)
    trail.moveTo(690, 270)
    trail.cubicTo(739, 325, 741, 399, 761, 481)
    stroke(trail, "#86765a", 5)
    stroke(trail, "#b49b72", 2)
