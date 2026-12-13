from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QGraphicsScene, QHBoxLayout, QLabel, QPushButton, QSizeGrip, QWidget


# 1920 × 1080 游戏截图中的地图内框，不含纸张边缘和标题。
_REFERENCE_SCREEN = QRect(0, 0, 1920, 1080)
_REFERENCE_MAP = QRect(591, 149, 740, 740)


def default_overlay_geometry(screen: QRect) -> QRect:
    """按全屏逻辑坐标缩放地图，保留内框相对屏幕中心的偏移。"""
    scale = min(screen.width(), screen.height()) / _REFERENCE_SCREEN.height()
    side = round(_REFERENCE_MAP.width() * scale)
    x = screen.width() / 2 + (_REFERENCE_MAP.x() - _REFERENCE_SCREEN.width() / 2) * scale
    y = screen.height() / 2 + (_REFERENCE_MAP.y() - _REFERENCE_SCREEN.height() / 2) * scale
    return QRect(screen.x() + round(x), screen.y() + round(y), side, side)


class MapOverlay(QWidget):
    """An independent desktop window for a calibrated layer."""

    FLAGS = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint

    def __init__(self):
        super().__init__(None, self.FLAGS)
        self.setWindowTitle("渡鸦地图悬浮层")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setMinimumSize(80, 80)
        self.layer = QPixmap()
        self.marker_scene = QGraphicsScene(self)
        self.map_bounds: QRectF | None = None
        self.aligned_geometry: QRect | None = None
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

    def set_layer(self, pixmap: QPixmap, geometry: QRect) -> None:
        self.marker_scene.clear()
        self.map_bounds = None
        self.layer = pixmap
        self.start_alignment(geometry)

    def set_live_markers(self, items, bounds: QRectF) -> None:
        self.layer = QPixmap()
        self.marker_scene.clear()
        self.map_bounds = QRectF(bounds)
        self.marker_scene.setSceneRect(bounds)
        for item in items:
            self.marker_scene.addItem(item)
        self.update()

    def start_alignment(self, geometry: QRect) -> None:
        self.aligned_geometry = QRect(geometry)
        self.reset_alignment()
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
        """恢复打开时的位置和尺寸，并复位图注缩放。

        直连图注按当前屏幕重新计算游戏地图内框；截图校准图层回到校准时的区域。
        """
        if self.map_bounds is not None:
            screen = self.screen() or QApplication.primaryScreen()
            self.start_alignment(default_overlay_geometry(screen.geometry()))
        elif self.aligned_geometry is not None:
            self.start_alignment(self.aligned_geometry)
        else:
            self.reset_alignment()

    def has_layer(self) -> bool:
        return self.map_bounds is not None or not self.layer.isNull()

    def set_editing(self, editing: bool) -> None:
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

    def clear_layer(self) -> None:
        self.hide()
        self.layer = QPixmap()
        self.map_bounds = None
        self.aligned_geometry = None
        self.marker_scene.clear()

    def closeEvent(self, event):
        self.clear_layer()
        super().closeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.grip.move(self.width() - self.grip.width(), self.height() - self.grip.height())

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            if self.editing:
                painter.fillRect(self.rect(), QColor(30, 24, 20, 32))
            target = QRectF(self.offset.x(), self.offset.y(),
                            self.width() * self.zoom_factor, self.height() * self.zoom_factor)
            if self.map_bounds is not None:
                self.marker_scene.render(painter, target, self.map_bounds, Qt.AspectRatioMode.IgnoreAspectRatio)
            elif not self.layer.isNull():
                painter.drawPixmap(target, self.layer, QRectF(self.layer.rect()))
            if self.editing:
                painter.setPen(QPen(QColor("#eab991"), 2, Qt.PenStyle.DashLine))
                painter.drawRect(self.rect().adjusted(1, 1, -1, -1))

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
