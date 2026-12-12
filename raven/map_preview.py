from math import hypot

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut, QTransform
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QGraphicsItem, QGraphicsScene,
    QGraphicsView, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)


def calibration_transform(source: list[QPointF], target: list[QPointF]) -> QTransform:
    def basis(points):
        first, second, third = points
        a, b = second - first, third - first
        det = a.x() * b.y() - a.y() * b.x()
        extent = hypot(a.x(), a.y()) * hypot(b.x(), b.y())
        if abs(det) < max(1, extent * 0.02):
            raise ValueError("校准点太近或接近一条直线，请选三个分散的地标。")
        return a, b, det

    a, b, det = basis(source)
    c, d, _ = basis(target)
    m11 = (c.x() * b.y() - d.x() * a.y()) / det
    m21 = (d.x() * a.x() - c.x() * b.x()) / det
    m12 = (c.y() * b.y() - d.y() * a.y()) / det
    m22 = (d.y() * a.x() - c.y() * b.x()) / det
    origin, destination = source[0], target[0]
    return QTransform(m11, m12, m21, m22,
                      destination.x() - m11 * origin.x() - m21 * origin.y(),
                      destination.y() - m12 * origin.x() - m22 * origin.y())


class CalibrationView(QGraphicsView):
    clicked = Signal(QPointF)

    def __init__(self, name: str):
        super().__init__()
        self.setAccessibleName(name)
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#212c29"))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.pixmap = QPixmap()
        self.press_pos = None
        self.fitted = True

    def set_image(self, pixmap: QPixmap, bounds: QRectF) -> None:
        self.pixmap = pixmap
        self.scene().setSceneRect(bounds)
        self.fitted = True
        self.fit_image()

    def fit_image(self) -> None:
        if not self.pixmap.isNull():
            self.resetTransform()
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fitted:
            self.fit_image()

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        if not self.pixmap.isNull():
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(self.sceneRect(), self.pixmap, QRectF(self.pixmap.rect()))
            painter.restore()

    def wheelEvent(self, event):
        scale = self.transform().m11()
        target = min(8.0, max(0.02, scale * 1.2 ** (event.angleDelta().y() / 120)))
        self.scale(target / scale, target / scale)
        self.fitted = False
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            start, self.press_pos = self.press_pos, None
            end = event.position().toPoint()
            if start is not None and (end - start).manhattanLength() < QApplication.startDragDistance():
                point = self.mapToScene(end)
                if not self.pixmap.isNull() and self.sceneRect().contains(point):
                    self.clicked.emit(point)


class MapPreview(QDialog):
    def __init__(self, name: str, pixmap: QPixmap, bounds: QRectF, markers: list[QGraphicsItem],
                 landmarks: list[QGraphicsItem], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"截图图注预览 · {name}")
        self.resize(1120, 660)
        self.setMinimumSize(640, 420)
        self.markers = [(item, QPointF(item.pos())) for item in markers]
        self.source: list[QPointF] = []
        self.target: list[QPointF] = []
        self.corners: list[QPointF] = []
        self.guides: list[QGraphicsItem] = []
        self.clip = None
        self.overlay_layer: tuple[QPixmap, QRect] | None = None

        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        open_button = QPushButton("打开截图…")
        open_button.clicked.connect(self.open_screenshot)
        toolbar.addWidget(open_button)
        self.reset_button = QPushButton("重新校准")
        self.reset_button.clicked.connect(self.reset_calibration)
        toolbar.addWidget(self.reset_button)
        self.show_markers = QCheckBox("显示图注")
        self.show_markers.setChecked(True)
        self.show_markers.setToolTip("切换图注显示（Ctrl+L）")
        self.show_markers.toggled.connect(self.toggle_markers)
        shortcut = QShortcut(QKeySequence("Ctrl+L"), self)
        shortcut.activated.connect(self.show_markers.click)
        toolbar.addWidget(self.show_markers)
        self.overlay_button = QPushButton("启用悬浮图层")
        self.overlay_button.clicked.connect(self.open_overlay)
        toolbar.addWidget(self.overlay_button)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        self.reference = CalibrationView("渡鸦地图")
        self.screenshot = CalibrationView("训练截图")
        for view, title in ((self.reference, "渡鸦地图"), (self.screenshot, "截图预览")):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            column.addWidget(view, 1)
            row.addLayout(column, 1)
        layout.addLayout(row, 1)
        self.reference.set_image(pixmap, bounds)
        for item in landmarks:
            self.reference.scene().addItem(item)
        self.reference.clicked.connect(self.pick_reference)
        self.screenshot.clicked.connect(self.pick_screenshot)
        self.reset_calibration()

    def open_screenshot(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "打开地图截图", "", "图片 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if filename:
            self.load_screenshot(filename)

    def load_screenshot(self, filename: str) -> bool:
        pixmap = QPixmap(filename)
        if pixmap.isNull():
            self.status.setText("无法读取截图，请选择有效的图片。")
            return False
        self.screenshot.set_image(pixmap, QRectF(pixmap.rect()))
        self.reset_calibration()
        return True

    def reset_calibration(self) -> None:
        for guide in self.guides:
            guide.scene().removeItem(guide)
        self.guides.clear()
        if self.clip is not None:
            for item, _ in self.markers:
                if item.parentItem() is self.clip:
                    item.setParentItem(None)
                    self.screenshot.scene().removeItem(item)
            self.screenshot.scene().removeItem(self.clip)
            self.clip = None
        self.source.clear()
        self.target.clear()
        self.corners.clear()
        ready = not self.screenshot.pixmap.isNull()
        self.reset_button.setEnabled(ready)
        self.show_markers.setEnabled(False)
        self.overlay_button.setEnabled(False)
        self.status.setText("在右侧截图上依次点地图内容区的左上角和右下角。" if ready
                            else "先打开一张地图截图，再选择要覆盖的区域。")

    def pick_reference(self, point: QPointF) -> None:
        if len(self.corners) != 2 or len(self.source) != len(self.target) or len(self.source) == 3:
            return
        self.source.append(point)
        self.add_guide(self.reference, point, len(self.source))
        self.status.setText(f"在右侧截图点击对应的第 {len(self.source)} 个地标。")

    def pick_screenshot(self, point: QPointF) -> None:
        if len(self.corners) == 0:
            self.corners.append(point)
            self.status.setText("点击截图中地图内容区的右下角。")
        elif len(self.corners) == 1:
            area = QRectF(self.corners[0], point)
            if area.width() < 10 or area.height() < 10:
                self.status.setText("请选择地图内容区内、位于第一个点右下方的角。")
                return
            self.corners.append(point)
            guide = self.screenshot.scene().addRect(area, QPen(QColor("#eab991"), 0))
            self.guides.append(guide)
            self.status.setText("在左侧渡鸦地图点击第 1 个对应地标。滚轮可缩放。")
        elif len(self.source) > len(self.target):
            if not QRectF(*self.corners).contains(point):
                self.status.setText("请在刚才圈定的地图区域内选择对应地标。")
                return
            self.target.append(point)
            self.add_guide(self.screenshot, point, len(self.target))
            if len(self.target) < 3:
                self.status.setText(f"在左侧渡鸦地图点击第 {len(self.target) + 1} 个对应地标。")
            else:
                self.project_markers()

    def add_guide(self, view: CalibrationView, point: QPointF, number: int) -> None:
        guide = view.scene().addSimpleText(f"＋{number}")
        guide.setBrush(QColor("#fff0ae"))
        guide.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        guide.setPos(point)
        self.guides.append(guide)

    def project_markers(self) -> None:
        try:
            transform = calibration_transform(self.source, self.target)
        except ValueError as error:
            self.reset_calibration()
            self.status.setText(f"{error} 请重新圈定截图地图区域。")
            return
        area = QRectF(*self.corners)
        self.clip = self.screenshot.scene().addRect(area, QPen(Qt.PenStyle.NoPen))
        self.clip.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape)
        visible = 0
        for item, point in self.markers:
            position = transform.map(point)
            if area.contains(position):
                item.setParentItem(self.clip)
                item.setPos(position)
                visible += 1
        for guide in self.guides:
            if guide.scene() == self.screenshot.scene():
                guide.hide()
        self.show_markers.setEnabled(True)
        self.overlay_button.setEnabled(visible > 0)
        self.toggle_markers(self.show_markers.isChecked())
        self.status.setText(f"已投影 {visible} 个图注。可切换图注显示，或重新校准。")

    def toggle_markers(self, visible: bool) -> None:
        if self.clip is not None:
            self.clip.setVisible(visible)

    def open_overlay(self) -> None:
        if self.clip is None:
            return
        area = self.clip.rect()
        size = area.toAlignedRect().size()
        if max(size.width(), size.height()) > 4096:
            size.scale(4096, 4096, Qt.AspectRatioMode.KeepAspectRatio)
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        if image.isNull():
            self.status.setText("无法创建悬浮图层，请缩小截图范围。")
            return
        image.fill(Qt.GlobalColor.transparent)
        self.clip.show()
        with QPainter(image) as painter:
            self.screenshot.scene().render(painter, QRectF(image.rect()), area, Qt.AspectRatioMode.IgnoreAspectRatio)
        self.toggle_markers(self.show_markers.isChecked())
        screen = self.screen().geometry()
        x_scale = screen.width() / self.screenshot.pixmap.width()
        y_scale = screen.height() / self.screenshot.pixmap.height()
        geometry = QRectF(screen.x() + area.x() * x_scale, screen.y() + area.y() * y_scale,
                          area.width() * x_scale, area.height() * y_scale).toAlignedRect()
        self.overlay_layer = QPixmap.fromImage(image), geometry
        self.accept()
