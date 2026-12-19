from time import perf_counter
from uuid import uuid4
from weakref import ref

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QGraphicsScene, QHBoxLayout, QLabel, QPushButton, QSizeGrip, QWidget
from shiboken6 import isValid

from .instance import OVERLAY_TITLE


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
        self.zoom_factor = 1.0
        self.offset = QPointF()
        self.editing = True
        self.drag_offset: QPoint | None = None
        self.pan_start: QPointF | None = None
        self.controls = QWidget(self)
        row = QHBoxLayout(self.controls)
        row.setContentsMargins(4, 4, 4, 4)
        lock = QPushButton("锁定悬浮层")
        lock.clicked.connect(self.lock)
        hide_button = QPushButton("隐藏")
        hide_button.clicked.connect(self.hide)
        reset = QPushButton("复位")
        reset.setToolTip("恢复默认位置和尺寸，并复位图注缩放")
        reset.clicked.connect(self.reset_layout)
        self.help = QLabel()
        self.help.setObjectName("subtitle")
        row.addWidget(lock)
        row.addWidget(hide_button)
        row.addWidget(reset)
        row.addWidget(self.help)
        self.help.setToolTip("左键拖动窗口，右键拖动图注，滚轮缩放图注，右下角调整覆盖范围。")
        self.grip = QSizeGrip(self)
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

    def start_alignment(self, geometry: QRect) -> None:
        self.reset_alignment()
        self.aligned = True
        self.setGeometry(geometry)
        self.controls.adjustSize()
        self.edit()

    def set_shortcut_label(self, label: str) -> None:
        self.help.setText(label or "快捷键不可用")
        self.controls.adjustSize()

    def reset_alignment(self) -> None:
        self.zoom_factor = 1.0
        self.offset = QPointF()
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
        self.marker_count = 0
        self.trace = None
        self.map_bounds = None
        self.marker_scene.clear()

    def closeEvent(self, event):
        self.clear_layer()
        super().closeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.grip.move(self.width() - self.grip.width(), self.height() - self.grip.height())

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
            if self.editing:
                painter.setPen(QPen(QColor("#eab991"), 2, Qt.PenStyle.DashLine))
                painter.drawRect(self.rect().adjusted(1, 1, -1, -1))

        if self.trace is not None and self.trace.painted is None and not self.editing:
            if self.marker_count:
                self.trace.painted_once()
            if self.trace.local_windows is None:
                self.trace.record_paint(self)

    def hideEvent(self, event):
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

    def wheelEvent(self, event):
        if self.editing:
            factor = min(8.0, max(0.25, self.zoom_factor * 1.15 ** (event.angleDelta().y() / 120)))
            anchor = event.position()
            self.offset = anchor + (self.offset - anchor) * (factor / self.zoom_factor)
            self.zoom_factor = factor
            self.update()
        event.accept()
