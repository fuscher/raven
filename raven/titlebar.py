from math import pi, sin

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QPoint,
    QRect,
    QRectF,
    QTimer,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QPushButton,
    QSizeGrip,
    QTabBar,
    QWidget,
)

from .status_mark import system_animations_enabled
from .theme import Palette

SEGMENT_DURATION = 240
SEGMENT_INSET = 3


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


class SegmentedTabBar(QTabBar):
    """Native tabs with an elastic selection inside a stationary track."""

    def __init__(self, colors: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._colors = colors
        self._from = QRectF()
        self._to = QRectF()
        self._progress = 1.0
        self._visible = False
        self._animations_enabled = system_animations_enabled()
        self._slide = QVariantAnimation(self)
        self._slide.setStartValue(0.0)
        self._slide.setEndValue(1.0)
        self._slide.setDuration(SEGMENT_DURATION)
        self._slide.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._slide.valueChanged.connect(self._set_progress)
        self._slide.finished.connect(self._settle)
        self._layout_sync = QTimer(self)
        self._layout_sync.setSingleShot(True)
        self._layout_sync.setInterval(0)
        self._layout_sync.timeout.connect(self._sync_after_layout)
        self.currentChanged.connect(self._follow_current)

    # -- indicator ---------------------------------------------------------
    def indicator_color(self) -> QColor:
        return QColor(self._colors.accent)

    def indicator_rect(self) -> QRectF | None:
        """Return the currently painted selection, if any."""
        if not self._visible:
            return None
        if self._progress >= 1.0 or self._from == self._to:
            return QRectF(self._to)
        start, end = self._from, self._to
        progress = max(0.0, min(1.0, self._progress))
        return self._interpolate_indicator(start, end, progress)

    def _interpolate_indicator(self, start: QRectF, end: QRectF, progress: float) -> QRectF:
        left = start.left() + (end.left() - start.left()) * progress
        right = start.right() + (end.right() - start.right()) * progress
        stretch = min(10.0, abs(end.center().x() - start.center().x()) * 0.12)
        stretch *= sin(pi * progress)
        top = start.top() + (end.top() - start.top()) * progress
        bottom = start.bottom() + (end.bottom() - start.bottom()) * progress
        return QRectF(left - stretch, top + stretch * 0.12,
                      right - left + 2 * stretch, bottom - top - stretch * 0.24)

    def animations_enabled(self) -> bool:
        return self._animations_enabled

    def set_animations_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._animations_enabled:
            return
        self._animations_enabled = enabled
        if not enabled and self.is_animating():
            self._slide.stop()
            self._settle()

    def is_animating(self) -> bool:
        return self._slide.state() == QAbstractAnimation.State.Running

    def sync_indicator(self) -> None:
        """Snap the selection to the current tab without animating."""
        self._layout_sync.stop()
        self._slide.stop()
        target = self._indicator_target(self.currentIndex())
        if target is None:
            self._visible = False
            self._progress = 1.0
            self.update()
            return
        self._from = QRectF(target)
        self._to = QRectF(target)
        self._progress = 1.0
        self._visible = True
        self.update()

    # -- geometry ----------------------------------------------------------
    def _indicator_target(self, index: int) -> QRectF | None:
        if index < 0 or index >= self.count() or not self.isTabVisible(index):
            return None
        inset = SEGMENT_INSET
        return QRectF(self.tabRect(index)).adjusted(inset, inset, -inset, -inset)

    def _follow_current(self, index: int) -> None:
        self._layout_sync.stop()
        target = self._indicator_target(index)
        if target is None:
            self._slide.stop()
            self._visible = False
            self._progress = 1.0
            if not self._to.isNull():
                self._from = QRectF(self._to)
            self.update()
            return

        if self._visible:
            start = self.indicator_rect() or QRectF(self._to)
        elif not self._to.isNull():
            start = QRectF(self._to)
        else:
            start = None

        self._slide.stop()
        self._visible = True
        self._to = QRectF(target)
        if start is None or start == target or not self._animations_enabled:
            self._from = QRectF(target)
            self._progress = 1.0
            self.update()
            return
        self._from = start
        self._progress = 0.0
        self.update()
        self._slide.start()

    def _set_progress(self, value) -> None:
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    def _settle(self) -> None:
        self._progress = 1.0
        self._from = QRectF(self._to)
        self.update()

    def _sync_after_layout(self) -> None:
        # A selection change lays tabs out before currentChanged arrives.  Keep
        # the animation when that layout already matches its target; snap only
        # for real resizes and text/icon changes.
        if self.is_animating():
            target = self._indicator_target(self.currentIndex())
            if target is not None and target == self._to:
                return
        self.sync_indicator()

    # -- events ------------------------------------------------------------
    def tabLayoutChange(self) -> None:
        super().tabLayoutChange()
        self._layout_sync.start()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.sync_indicator()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.sync_indicator()

    def hideEvent(self, event) -> None:
        self._layout_sync.stop()
        self._slide.stop()
        self._visible = False
        super().hideEvent(event)


    def set_colors(self, colors: Palette) -> None:
        self._colors = colors
        self.update()

    def paintEvent(self, event) -> None:
        track = QRectF()
        for index in range(self.count()):
            if self.isTabVisible(index):
                track = track.united(QRectF(self.tabRect(index)))
        track = track.intersected(QRectF(self.rect())).adjusted(.5, .5, -.5, -.5)
        if not track.isEmpty():
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QColor(self._colors.line))
                painter.setBrush(QColor(self._colors.sunken))
                painter.drawRoundedRect(track, 10, 10)
                rect = self.indicator_rect()
                if rect:
                    painter.setClipRect(track)
                    edge = self.indicator_color()
                    edge.setAlpha(150)
                    painter.setPen(edge)
                    painter.setBrush(QColor(self._colors.selected))
                    painter.drawRoundedRect(rect, 7, 7)
        QTabBar.paintEvent(self, event)


class HeaderBar(QWidget):
    """窗口最上方的单行外壳：品牌、页签、操作和窗口按钮共用一行。"""

    maximized_changed = Signal(bool)

    def __init__(self, window: QWidget, close_label: str, colors: Palette):
        super().__init__(window)
        self.owner = window
        self.drag_origin: QPoint | None = None
        self.brand: QWidget | None = None
        self.actions: QWidget | None = None
        self.setObjectName("headerBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setProperty("maximizedWindow", "false")
        self.box = QHBoxLayout(self)
        self.box.setContentsMargins(12, 0, 0, 0)
        self.box.setSpacing(0)

        self.tabs = SegmentedTabBar(colors)
        self.tabs.setObjectName("headerTabs")
        self.tabs.setAccessibleName("页面")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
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

    def set_maximized_state(self, maximized: bool) -> None:
        self.setProperty("maximizedWindow", "true" if maximized else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def eventFilter(self, watched, event):
        if watched is self.owner and event.type() == QEvent.Type.WindowStateChange:
            maximized = self.owner.isMaximized()
            self.maximize.action = "restore" if maximized else "maximize"
            self.maximize.set_label("还原" if maximized else "最大化")
            self.maximize.update()
            self.set_maximized_state(maximized)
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
