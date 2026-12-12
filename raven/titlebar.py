from PySide6.QtCore import QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QSizeGrip, QWidget


def transparent_icon(source: QImage) -> QIcon:
    # Extract the copper silhouette once, before Qt scales it for each window and the taskbar.
    if source.isNull():
        return QIcon()
    image = QImage(source.size(), QImage.Format.Format_ARGB32_Premultiplied)
    background = source.pixelColor(0, 0).red()
    copper = QColor("#c68f6d")
    contrast = max(1, copper.red() - background)
    for y in range(source.height()):
        for x in range(source.width()):
            coverage = (source.pixelColor(x, y).red() - background) / contrast
            copper.setAlphaF(min(1.0, max(0.0, (coverage - 0.04) / 0.92)))
            image.setPixelColor(x, y, copper)
    return QIcon(QPixmap.fromImage(image))


class CornerGrip(QSizeGrip):
    def __init__(self, window: QWidget):
        super().__init__(window)
        self.setToolTip("拖动调整窗口大小")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(QColor("#9f9387"))
        right, bottom = self.width() - 3, self.height() - 3
        for length in (3, 6, 9):
            painter.drawLine(right - length, bottom, right, bottom - length)


class CaptionButton(QPushButton):
    def __init__(self, action: str, label: str):
        super().__init__()
        self.action = action
        self.setObjectName("captionClose" if action == "close" else "captionButton")
        self.setFixedSize(44, 32)
        self.set_label(label)

    def set_label(self, label: str) -> None:
        self.setAccessibleName(label)
        self.setToolTip(label)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(QPen(self.palette().buttonText().color(), 1))
        painter.translate(self.width() // 2, self.height() // 2)
        if self.action == "minimize":
            painter.drawLine(-5, 2, 5, 2)
        elif self.action == "close":
            painter.drawLine(-4, -4, 4, 4)
            painter.drawLine(4, -4, -4, 4)
        elif self.action == "restore":
            painter.drawPolyline([QPoint(-2, -3), QPoint(-2, -5), QPoint(5, -5),
                                  QPoint(5, 2), QPoint(3, 2)])
            painter.drawRect(QRect(-5, -2, 8, 8))
        else:
            painter.drawRect(QRect(-5, -5, 10, 10))


class TitleBar(QWidget):
    maximized_changed = Signal(bool)

    def __init__(self, window: QWidget, close_label: str):
        super().__init__(window)
        self.owner = window
        self.drag_origin: QPoint | None = None
        self.setObjectName("titleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(0)
        if not window.windowIcon().isNull():
            emblem = QLabel()
            emblem.setObjectName("titleEmblem")
            emblem.setPixmap(window.windowIcon().pixmap(18, 18))
            emblem.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(emblem)
            layout.addSpacing(6)
        title = QLabel(window.windowTitle())
        title.setObjectName("titleBarLabel")
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(title)
        layout.addStretch()

        self.minimize = CaptionButton("minimize", "最小化")
        self.maximize = CaptionButton("maximize", "最大化")
        self.close_button = CaptionButton("close", close_label)
        self.minimize.clicked.connect(window.showMinimized)
        self.maximize.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)
        for button in (self.minimize, self.maximize, self.close_button):
            layout.addWidget(button)
        window.installEventFilter(self)

    def toggle_maximized(self) -> None:
        if self.owner.isMaximized():
            self.owner.showNormal()
        else:
            self.owner.showMaximized()

    def eventFilter(self, watched, event):
        if watched is self.owner and event.type() == QEvent.Type.WindowStateChange:
            maximized = self.owner.isMaximized()
            self.maximize.action = "restore" if maximized else "maximize"
            self.maximize.set_label("还原" if maximized else "最大化")
            self.maximize.update()
            self.maximized_changed.emit(maximized)
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_origin = event.globalPosition().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            distance = (event.globalPosition().toPoint() - self.drag_origin).manhattanLength()
            if distance >= QApplication.startDragDistance():
                self.drag_origin = None
                self.owner.windowHandle().startSystemMove()
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.drag_origin = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_origin = None
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
