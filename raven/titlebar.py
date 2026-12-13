from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QSizeGrip, QTabBar, QWidget

from .theme import keyed_mark


def transparent_icon(source: QImage) -> QIcon:
    # Extract the copper silhouette once, before Qt scales it for each window and the taskbar.
    pixmap = keyed_mark(source, "#c68f6d")
    return QIcon(pixmap) if not pixmap.isNull() else QIcon()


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


class HeaderBar(QWidget):
    """窗口最上方的单行外壳：品牌、页签、操作和窗口按钮共用一行。"""

    maximized_changed = Signal(bool)

    def __init__(self, window: QWidget, close_label: str):
        super().__init__(window)
        self.owner = window
        self.drag_origin: QPoint | None = None
        self.brand: QWidget | None = None
        self.actions: QWidget | None = None
        self.setObjectName("headerBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.box = QHBoxLayout(self)
        self.box.setContentsMargins(12, 0, 0, 0)
        self.box.setSpacing(0)

        self.tabs = QTabBar()
        self.tabs.setAccessibleName("页面")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tabs.setIconSize(QSize(16, 16))
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.box.addWidget(self.tabs, 0, Qt.AlignmentFlag.AlignVCenter)
        self.box.addStretch(1)

        self.minimize = CaptionButton("minimize", "最小化")
        self.maximize = CaptionButton("maximize", "最大化")
        self.close_button = CaptionButton("close", close_label)
        self.minimize.clicked.connect(window.showMinimized)
        self.maximize.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)
        for button in (self.minimize, self.maximize, self.close_button):
            self.box.addWidget(button)
        window.installEventFilter(self)

    def set_brand(self, widget: QWidget) -> None:
        if self.brand is not None:
            self.box.removeWidget(self.brand)
            self.brand.deleteLater()
        self.brand = widget
        self.box.insertWidget(0, widget, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_actions(self, widget: QWidget) -> None:
        if self.actions is not None:
            self.box.removeWidget(self.actions)
            self.actions.deleteLater()
        self.actions = widget
        self.box.insertWidget(self.box.indexOf(self.minimize), widget, 0,
                              Qt.AlignmentFlag.AlignVCenter)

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
