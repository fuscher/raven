from time import perf_counter
from uuid import uuid4
from weakref import ref

from PySide6.QtCore import QVariantAnimation, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QGraphicsScene, QWidget
from shiboken6 import isValid

from .instance import OVERLAY_TITLE
from .overlay_editor import EditorGrip, OverlayToolbar
from .status_mark import system_animations_enabled


# 1920 × 1080 游戏截图中的地图内框，不含纸张边缘和标题。
_REFERENCE_SCREEN = QRect(0, 0, 1920, 1080)
_REFERENCE_MAP = QRect(591, 149, 740, 740)


def default_overlay_geometry(screen: QRect) -> QRect:
    return map_frame_geometry(screen)


def map_frame_geometry(screen: QRect) -> QRect:
    """按全屏逻辑坐标缩放地图，保留内框相对屏幕中心的偏移。"""
    scale = min(screen.width(), screen.height()) / _REFERENCE_SCREEN.height()
    side = round(_REFERENCE_MAP.width() * scale)
    x = screen.width() / 2 + (_REFERENCE_MAP.x() - _REFERENCE_SCREEN.width() / 2) * scale
    y = screen.height() / 2 + (_REFERENCE_MAP.y() - _REFERENCE_SCREEN.height() / 2) * scale
    return QRect(screen.x() + round(x), screen.y() + round(y), side, side)


def _map_target(overlay_geometry: QRect, zoom_factor: float, offset: QPointF) -> QRectF | None:
    if not isinstance(overlay_geometry, QRect) or not isinstance(offset, QPointF):
        return None
    if type(zoom_factor) not in (int, float) or zoom_factor <= 0:
        return None
    width = overlay_geometry.width() * float(zoom_factor)
    height = overlay_geometry.height() * float(zoom_factor)
    if width <= 0 or height <= 0:
        return None
    return QRectF(offset.x(), offset.y(), width, height)


def scene_point(global_pos, overlay_geometry: QRect, map_bounds: QRectF | None,
                zoom_factor: float = 1.0, offset: QPointF | None = None) -> QPointF | None:
    """Convert a global screen position into map scene coordinates."""
    if map_bounds is None or map_bounds.isEmpty():
        return None
    try:
        local = QPointF(global_pos) - QPointF(overlay_geometry.topLeft())
    except (TypeError, ValueError):
        return None
    target = _map_target(overlay_geometry, zoom_factor, offset or QPointF())
    if target is None or not target.contains(local):
        return None
    x = map_bounds.left() + (local.x() - target.left()) / target.width() * map_bounds.width()
    y = map_bounds.top() + (local.y() - target.top()) / target.height() * map_bounds.height()
    point = QPointF(x, y)
    return point if map_bounds.contains(point) else None


def screen_point(scene: QPointF, overlay_geometry: QRect, map_bounds: QRectF | None,
                 zoom_factor: float = 1.0, offset: QPointF | None = None) -> QPointF | None:
    """Convert a map scene position into a global screen position."""
    if map_bounds is None or map_bounds.isEmpty() or not isinstance(scene, QPointF):
        return None
    if not map_bounds.contains(scene):
        return None
    target = _map_target(overlay_geometry, zoom_factor, offset or QPointF())
    if target is None:
        return None
    x = target.left() + (scene.x() - map_bounds.left()) / map_bounds.width() * target.width()
    y = target.top() + (scene.y() - map_bounds.top()) / map_bounds.height() * target.height()
    return QPointF(overlay_geometry.left() + x, overlay_geometry.top() + y)


class MapOverlay(QWidget):
    """An independent desktop window for live map markers."""

    FLAGS = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint

    _shared = None

    @classmethod
    def acquire(cls, page):
        """The main page and any later owner share the same top-level widget."""
        overlay = cls._shared() if cls._shared else None
        if overlay is None or not isValid(overlay):
            overlay = cls()
            cls._shared = ref(overlay)
        owner = overlay.owner() if overlay.owner else None
        if owner is not page:
            if owner is not None and isValid(owner):
                if owner.auto_controller:
                    owner.auto_controller.cancel()
                owner.overlay = None
            if overlay.owner:
                overlay.clear_layer()
                overlay.pending_selection = False
            overlay.owner = ref(page)
        return overlay

    def __init__(self):
        super().__init__(None, self.FLAGS)
        self.setWindowTitle(OVERLAY_TITLE)
        self.owner = None
        self.aligned = False
        self.pending_selection = False
        self.instance_id = uuid4().hex[:12]
        self.layer_map_id = None
        self.layer_version = 0
        self.marker_count = 0
        self.display_version = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setMinimumSize(80, 80)
        self.trace = None
        self.marker_scene = QGraphicsScene(self)
        self.map_bounds: QRectF | None = None
        self.quick_marks = ()
        self.quick_mark_map_id = None
        self.zoom_factor = 1.0
        self.offset = QPointF()
        self.editing = True
        self.drag_offset: QPoint | None = None
        self.pan_start: QPointF | None = None
        self.feedback_text = ""
        self.feedback_point: QPointF | None = None
        self.feedback_timer = QTimer(self)
        self.feedback_timer.setSingleShot(True)
        self.feedback_timer.timeout.connect(self.clear_feedback)
        self.controls = OverlayToolbar(self)
        self.grip = EditorGrip(self)
        self.size_opacity = 0.0
        self.size_timer = QTimer(self)
        self.size_timer.setSingleShot(True)
        self.size_timer.timeout.connect(self._fade_size)
        self.size_fade = QVariantAnimation(self)
        self.size_fade.setStartValue(1.0)
        self.size_fade.setEndValue(0.0)
        self.size_fade.valueChanged.connect(self._set_size_opacity)
        QApplication.instance().aboutToQuit.connect(self.close)

    def set_live_markers(self, items, bounds: QRectF, map_id: str) -> bool:
        # Build offscreen, then publish one complete scene. A nested update wins.
        version = self.layer_version
        scene = QGraphicsScene()
        scene.setSceneRect(bounds)
        count = 0
        for item in items:
            scene.addItem(item)
            count += 1
        owner = self.owner() if self.owner else None
        if (version != self.layer_version or owner is None or not isValid(owner)
                or owner.overlay is not self
                or owner.map_id != map_id):
            return False
        old_scene = self.marker_scene
        scene.setParent(self)
        self.marker_scene = scene
        self.layer_map_id = map_id
        self.layer_version += 1
        self.marker_count = count
        self.map_bounds = QRectF(bounds)
        if self.isVisible():
            self.display_version = self.layer_version
        old_scene.clear()
        old_scene.deleteLater()
        self.update()
        return True

    def set_quick_marks(self, marks, map_id: str) -> bool:
        owner = self.owner() if self.owner else None
        if (owner is None or not isValid(owner) or owner.overlay is not self
                or owner.map_id != map_id):
            return False
        self.quick_marks = tuple(marks)
        self.quick_mark_map_id = map_id
        self.update()
        return True

    def show_feedback(self, text: str, point: QPointF | None = None, duration: int = 1400) -> None:
        self.feedback_text = str(text)
        self.feedback_point = QPointF(point) if point is not None else None
        self.feedback_timer.start(max(1, int(duration)))
        self.update()

    def clear_feedback(self) -> None:
        self.feedback_timer.stop()
        if not self.feedback_text and self.feedback_point is None:
            return
        self.feedback_text = ""
        self.feedback_point = None
        self.update()

    def start_alignment(self, geometry: QRect) -> None:
        self.reset_alignment()
        self.aligned = True
        self.setGeometry(geometry)
        self.controls.position = None
        self.edit()

    def set_shortcut_label(self, label: str) -> None:
        self.controls.shortcut = label

    def reset_alignment(self) -> None:
        self.zoom_factor = 1.0
        self.offset = QPointF()
        self.controls.sync_zoom()
        self.update()

    def reset_layout(self) -> None:
        """恢复打开时的位置和尺寸，并复位图注缩放。"""
        if self.map_bounds is not None:
            screen = self.screen() or QApplication.primaryScreen()
            self.start_alignment(default_overlay_geometry(screen.geometry()))
        else:
            self.reset_alignment()

    def has_layer(self) -> bool:
        owner = self.owner() if self.owner else None
        return (self.map_bounds is not None and owner is not None and isValid(owner)
                and owner.overlay is self and self.layer_map_id == owner.map_id)

    def scene_point(self, global_pos) -> QPointF | None:
        return scene_point(global_pos, self.geometry(), self.map_bounds,
                           self.zoom_factor, self.offset)

    def scene_point_for_mark(self, global_pos) -> QPointF | None:
        """Convert a position unless it is on an editing control."""
        if self.editing:
            local = self.mapFromGlobal(QPoint(global_pos))
            if (self.controls.geometry().contains(local) or self.grip.geometry().contains(local)
                    or self.controls.menu_contains(QPoint(global_pos))):
                return None
        return self.scene_point(global_pos)

    def screen_point(self, point: QPointF) -> QPointF | None:
        return screen_point(point, self.geometry(), self.map_bounds,
                            self.zoom_factor, self.offset)

    def quick_mark_at(self, global_pos, threshold: float = 14.0):
        try:
            cursor = QPointF(global_pos)
        except (TypeError, ValueError):
            return None
        limit = float(threshold) ** 2
        nearest = None
        nearest_key = None
        for index, mark in enumerate(self.quick_marks):
            if getattr(mark, "map_id", None) != self.quick_mark_map_id:
                continue
            screen = self.screen_point(QPointF(mark.x, mark.y))
            if screen is None:
                continue
            distance = (screen.x() - cursor.x()) ** 2 + (screen.y() - cursor.y()) ** 2
            if distance <= limit:
                key = (distance, -index)
                if nearest_key is None or key < nearest_key:
                    nearest, nearest_key = mark, key
        return nearest

    def set_editing(self, editing: bool) -> None:
        if not self.has_layer():
            self.hide()
            return
        geometry = self.geometry()
        self.editing = editing
        self.drag_offset = None
        self.pan_start = None
        flags = self.FLAGS
        if not editing:
            flags |= Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not editing)
        self.setGeometry(geometry)
        if editing:
            self.controls.sync_zoom()
            self.controls.arrange()
        self.controls.setVisible(editing)
        self.grip.setVisible(editing)
        self.aligned = True
        self.display_version = self.layer_version
        self.show()
        self.raise_()
        self.update()

    def edit(self) -> None:
        if self.has_layer():
            self.set_editing(True)

    def lock(self) -> None:
        self.set_editing(False)

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide()
        elif self.has_layer():
            self.lock()

    def clear_layer(self, *, preserve_alignment=False) -> None:
        self.hide()
        if not preserve_alignment:
            self.aligned = False
        self.display_version = None
        self.layer_version += 1
        self.layer_map_id = None
        self.quick_marks = ()
        self.quick_mark_map_id = None
        self.marker_count = 0
        self.trace = None
        self.map_bounds = None
        self.marker_scene.clear()
        self.clear_feedback()

    def closeEvent(self, event):
        self.clear_layer()
        super().closeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.grip.move(self.width() - self.grip.width(), self.height() - self.grip.height())
        if self.editing:
            self.controls.arrange()
            if self.isVisible() and event.oldSize().isValid() and QApplication.mouseButtons() & Qt.LeftButton:
                self.size_fade.stop()
                self._set_size_opacity(1.0)
                self.size_timer.start(250)

    def _set_size_opacity(self, value):
        self.size_opacity = value
        self.update()

    def _fade_size(self):
        if QApplication.mouseButtons() & Qt.LeftButton:
            self.size_timer.start(100)
            return
        self.size_fade.setDuration(300 if system_animations_enabled() else 0)
        self.size_fade.start()

    def _paint_editor(self, painter):
        painter.save()
        edge = QColor(self.controls.edge)
        edge.setAlpha(95)
        painter.setPen(QPen(edge, 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.setPen(QPen(self.controls.edge, 2))
        for corner, x, y in ((self.rect().topLeft(), 1, 1), (self.rect().topRight(), -1, 1),
                             (self.rect().bottomLeft(), 1, -1), (self.rect().bottomRight(), -1, -1)):
            start = corner + QPoint(x, y)
            painter.drawLine(start, start + QPoint(16 * x, 0))
            painter.drawLine(start, start + QPoint(0, 16 * y))
        if self.size_opacity:
            painter.setOpacity(self.size_opacity)
            font = painter.font()
            font.setPixelSize(12 if self.width() >= 130 else 10)
            painter.setFont(font)
            text = f"{self.width()} × {self.height()}"
            width = min(self.width() - 4, painter.fontMetrics().horizontalAdvance(text) + 16)
            box = QRect((self.width() - width) // 2, (self.height() - 22) // 2, width, 22)
            if self.controls.geometry().intersects(box):
                box.moveTop(self.controls.geometry().bottom() + 2)
            if self.grip.geometry().intersects(box):
                box.moveLeft(1)
                box.setRight(self.grip.x() - 1)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(12, 17, 23, 224))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor("#f4f6f8"))
            painter.drawText(box, Qt.AlignCenter, text)
        painter.restore()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            # Clear the dirty region of the translucent backing store, including
            # pixels where the previous map had markers and the new one has none.
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(event.rect(), Qt.GlobalColor.transparent)
            if self.pending_selection or self.display_version != self.layer_version or not self.has_layer():
                return
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            if self.editing:
                painter.fillRect(self.rect(), QColor(30, 24, 20, 32))
            target = QRectF(self.offset.x(), self.offset.y(),
                            self.width() * self.zoom_factor, self.height() * self.zoom_factor)
            if self.map_bounds is not None:
                self.marker_scene.render(painter, target, self.map_bounds, Qt.AspectRatioMode.IgnoreAspectRatio)
            self._paint_quick_marks(painter)
            if self.editing:
                self._paint_editor(painter)

            self._paint_feedback(painter)

        if self.trace is not None and self.trace.painted is None and not self.editing:
            if self.marker_count:
                self.trace.painted_once()
            if self.trace.local_windows is None:
                self.trace.record_paint(self)

    def _paint_quick_marks(self, painter: QPainter) -> None:
        if self.quick_mark_map_id != self.layer_map_id:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont()
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        for mark in self.quick_marks:
            screen = self.screen_point(QPointF(mark.x, mark.y))
            if screen is None:
                continue
            local = screen - QPointF(self.geometry().topLeft())
            radius = 9.0
            painter.setPen(QPen(QColor("#1c2420"), 1.5))
            painter.setBrush(QColor("#d47b43"))
            painter.drawEllipse(local, radius, radius)
            painter.setPen(QColor("#fff8eb"))
            painter.drawText(QRectF(local.x() - radius, local.y() - radius,
                                    radius * 2, radius * 2),
                             Qt.AlignmentFlag.AlignCenter, str(mark.number))
        painter.restore()

    def _paint_feedback(self, painter: QPainter) -> None:
        if not self.feedback_text:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.feedback_point is not None:
            screen = self.screen_point(self.feedback_point)
            if screen is not None:
                local = screen - QPointF(self.geometry().topLeft())
                painter.setPen(QPen(QColor("#f6d36b"), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(local, 16, 16)
        box = QRectF(12, 12, max(180, self.width() - 24), 28)
        if self.editing:
            box.setWidth(self.width() - 24)
            if box.intersects(QRectF(self.controls.geometry())):
                box.moveTop(self.controls.geometry().bottom() + 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(16, 20, 18, 220))
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QColor("#f4efe3"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.feedback_text)
        painter.restore()

    def hideEvent(self, event):
        self.size_timer.stop()
        self.size_fade.stop()
        self.size_opacity = 0.0
        self.display_version = None
        if self.trace is not None:
            self.trace.hidden = perf_counter()
            self.trace = None
        super().hideEvent(event)

    def mousePressEvent(self, event):
        if self.editing and event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = event.globalPosition().toPoint() - self.pos()
        elif self.editing and event.button() == Qt.MouseButton.RightButton:
            self.pan_start = event.position()

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self.drag_offset)
        elif self.pan_start is not None:
            self.offset += event.position() - self.pan_start
            self.pan_start = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        self.drag_offset = None
        self.pan_start = None

    def zoom_to(self, factor: float, anchor: QPointF | None = None) -> None:
        if not self.editing:
            return
        factor = min(8.0, max(0.25, factor))
        if anchor is None:
            anchor = QPointF(self.width() / 2, self.height() / 2)
        self.offset = anchor + (self.offset - anchor) * (factor / self.zoom_factor)
        self.zoom_factor = factor
        self.controls.sync_zoom()
        self.update()

    def zoom_by_step(self, steps: float, anchor: QPointF | None = None) -> None:
        self.zoom_to(self.zoom_factor * 1.15 ** steps, anchor)

    def wheelEvent(self, event):
        if self.editing:
            self.zoom_by_step(event.angleDelta().y() / 120, event.position())
        event.accept()
