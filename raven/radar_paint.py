"""悬浮窗小地图绘制：视图变换、标记与玩家箭头（纯函数，主地图与悬浮层共享）。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF

from .tarkov_map_view import MARKER_COLORS, MapMarker

MIN_ZOOM = 0.5
MAX_ZOOM = 10.0
# 100% = 在默认 360×360 窗口下整图适配的尺度；默认局部视野约为整图的 2.5×（可见宽度约 40%）。
REFERENCE_VIEW_SIZE = 360.0
DEFAULT_LOCAL_ZOOM = 2.5
LABEL_MIN_ZOOM = 3.0
ARROW_SCREEN_SIZE = 18.0
STALE_ARROW_OPACITY = 0.35
FOV_HALF_ANGLE_DEG = 30.0
FOV_RADIUS = 38.0


@dataclass(frozen=True)
class ViewTransform:
    """地图逻辑坐标 → 窗口像素坐标。"""

    scale: float
    center: QPointF
    width: float
    height: float

    def to_screen(self, px: float, py: float) -> QPointF:
        return QPointF(
            (px - self.center.x()) * self.scale + self.width / 2.0,
            (py - self.center.y()) * self.scale + self.height / 2.0,
        )

    def to_map(self, sx: float, sy: float) -> QPointF:
        if self.scale <= 0:
            return QPointF(self.center)
        return QPointF(
            (sx - self.width / 2.0) / self.scale + self.center.x(),
            (sy - self.height / 2.0) / self.scale + self.center.y(),
        )


def clamp_zoom(zoom: float) -> float:
    try:
        value = float(zoom)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(value):
        return 1.0
    return max(MIN_ZOOM, min(MAX_ZOOM, value))


def clamp_center(center: QPointF, map_width: float, map_height: float) -> QPointF:
    """中心点限制在地图范围内，允许边缘留白，但地图不会被完全移出窗口。"""

    return QPointF(
        max(0.0, min(map_width, center.x())),
        max(0.0, min(map_height, center.y())),
    )


def fit_scale(width: float, height: float, map_width: float, map_height: float) -> float:
    if width <= 0 or height <= 0 or map_width <= 0 or map_height <= 0:
        return 0.0
    return min(width / map_width, height / map_height)


def reference_scale(map_width: float, map_height: float) -> float:
    """默认窗口尺寸下整图适配的像素/地图逻辑像素比例。"""

    return fit_scale(REFERENCE_VIEW_SIZE, REFERENCE_VIEW_SIZE, map_width, map_height)


def view_scale(map_width: float, map_height: float, zoom: float) -> float:
    """地图比例尺独立于窗口尺寸：窗口改大小只改变可见范围，不改变缩放比例。"""

    return reference_scale(map_width, map_height) * clamp_zoom(zoom)


def compute_absolute_view(
    width: float,
    height: float,
    map_width: float,
    map_height: float,
    scale: float,
    center: QPointF,
    *,
    clamp: bool = True,
) -> ViewTransform:
    clamped = clamp_center(center, map_width, map_height) if clamp else QPointF(center)
    return ViewTransform(
        scale=max(0.0, float(scale)),
        center=clamped,
        width=float(width),
        height=float(height),
    )


def compute_view(
    width: float,
    height: float,
    map_width: float,
    map_height: float,
    zoom: float,
    center: QPointF,
) -> ViewTransform:
    scale = fit_scale(width, height, map_width, map_height) * clamp_zoom(zoom)
    clamped = clamp_center(center, map_width, map_height)
    return ViewTransform(scale=scale, center=clamped, width=width, height=height)


def zoom_anchored(
    width: float,
    height: float,
    map_width: float,
    map_height: float,
    zoom: float,
    center: QPointF,
    anchor: QPointF,
    factor: float,
) -> tuple[float, QPointF]:
    """以 anchor 处地图点为锚缩放，返回新的 (zoom, center)。"""

    if factor <= 0 or not math.isfinite(factor):
        return clamp_zoom(zoom), clamp_center(center, map_width, map_height)
    old_zoom = clamp_zoom(zoom)
    new_zoom = clamp_zoom(old_zoom * factor)
    old_view = compute_view(width, height, map_width, map_height, old_zoom, center)
    if old_view.scale <= 0:
        return new_zoom, clamp_center(center, map_width, map_height)
    anchor_map = old_view.to_map(anchor.x(), anchor.y())
    new_scale = fit_scale(width, height, map_width, map_height) * new_zoom
    new_center = QPointF(
        anchor_map.x() - (anchor.x() - width / 2.0) / new_scale,
        anchor_map.y() - (anchor.y() - height / 2.0) / new_scale,
    )
    return new_zoom, clamp_center(new_center, map_width, map_height)


def paint_markers(
    painter: QPainter,
    view: ViewTransform,
    markers,
    *,
    show_labels: bool,
    widget_width: float,
    widget_height: float,
    palette,
    font=None,
) -> None:
    """绘制地图标记；标签仅在 show_labels 为真（高缩放）时显示。"""

    if view.scale <= 0:
        return
    marker_font = QFont(font) if font is not None else QFont(painter.font())
    marker_font.setPixelSize(11)
    marker_font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(marker_font)
    for marker in markers:
        screen = view.to_screen(marker.x, marker.y)
        x, y = screen.x(), screen.y()
        if x < -40 or x > widget_width + 40 or y < -40 or y > widget_height + 40:
            continue
        color = QColor(MARKER_COLORS.get(marker.kind, palette.accent))
        painter.save()
        painter.setPen(QPen(QColor("#0b1116"), 2))
        painter.setBrush(color)
        if marker.layer == "transits":
            points = QPolygonF([
                QPointF(x, y - 8), QPointF(x + 8, y),
                QPointF(x, y + 8), QPointF(x - 8, y),
            ])
            painter.drawPolygon(points)
        else:
            painter.drawRoundedRect(QRectF(x - 8, y - 8, 16, 16), 4, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#0b1116"))
        painter.drawEllipse(QPointF(x, y), 2.4, 2.4)
        if show_labels:
            _paint_label(painter, color, marker.label, x, y, widget_width, widget_height)
        painter.restore()


def _paint_label(
    painter: QPainter,
    color: QColor,
    text: str,
    x: float,
    y: float,
    widget_width: float,
    widget_height: float,
) -> None:
    metrics = painter.fontMetrics()
    text_width = metrics.horizontalAdvance(text) + 12
    text_height = metrics.height() + 6
    label_rect = QRectF(x + 12, y - text_height / 2, text_width, text_height)
    if label_rect.right() > widget_width - 6:
        label_rect.moveRight(x - 12)
    if label_rect.left() < 6:
        label_rect.moveLeft(6)
    if label_rect.top() < 6:
        label_rect.moveTop(6)
    if label_rect.bottom() > widget_height - 6:
        label_rect.moveBottom(widget_height - 6)
    border = QColor(color)
    border.setAlpha(160)
    painter.setPen(QPen(border, 1))
    painter.setBrush(QColor(8, 12, 16, 215))
    painter.drawRoundedRect(label_rect, 4, 4)
    painter.setPen(QColor("#f2ece2"))
    painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, text)


def paint_player(
    painter: QPainter,
    position: QPointF,
    yaw: float,
    *,
    stale: bool = False,
    show_fov: bool = True,
) -> None:
    """绘制玩家箭头：屏幕像素固定大小，白色填充 + 深色描边，顺时针从正上方旋转。"""

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if stale:
        painter.setOpacity(STALE_ARROW_OPACITY)
    painter.translate(position)
    painter.rotate(yaw % 360.0)
    if show_fov:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(242, 236, 226, 30))
        spread = math.radians(FOV_HALF_ANGLE_DEG)
        arc_points = [QPointF(0.0, 0.0)]
        steps = 12
        for index in range(steps + 1):
            angle = -math.pi / 2.0 - spread + (2.0 * spread) * index / steps
            arc_points.append(
                QPointF(math.cos(angle) * FOV_RADIUS, math.sin(angle) * FOV_RADIUS)
            )
        painter.drawPolygon(QPolygonF(arc_points))
    half = ARROW_SCREEN_SIZE / 2.0
    arrow = QPolygonF([
        QPointF(0.0, -half),
        QPointF(half * 0.72, half * 0.78),
        QPointF(0.0, half * 0.38),
        QPointF(-half * 0.72, half * 0.78),
    ])
    painter.setPen(QPen(QColor("#0b1116"), 2))
    painter.setBrush(QColor("#f7f3ec"))
    painter.drawPolygon(arrow)
    painter.restore()
