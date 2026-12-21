"""Reveal the live main window after the raven feathers settle."""

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid

from . import ASSETS_DIR
from .theme import PALETTES, Palette, window_radius, wordmark


def _phase(time: float, start: float, end: float) -> float:
    progress = min(1.0, max(0.0, (time - start) / (end - start)))
    return progress * progress * (3.0 - 2.0 * progress)


class StartupIntro(QWidget):
    def __init__(self, window: QWidget, palette: Palette):
        super().__init__(window)
        # Override the application's opaque QWidget background during the fade.
        self.setStyleSheet("background: transparent;")
        self._ms = 0.0
        theme = next(key for key, value in PALETTES.items() if value == palette)
        self._palette = palette
        self._sheet = QPixmap(str(ASSETS_DIR / f"intro-{theme}.png"))
        self._wordmark = wordmark("#f3e6d3" if theme == "copper" else palette.text, 24)
        self._colors = {
            "copper": ("#211d19", "#191817", "#101113", "#0b0d0f"),
            "atlas": ("#fffefa", "#faf9f4", "#efeee9", "#e6e5df"),
            "signal": ("#11303a", "#0d222e", "#091420", "#070d17"),
        }[theme]
        self._backdrop = QPixmap()
        self._previous_focus = window.focusWidget()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setGeometry(window.rect())
        window.installEventFilter(self)

        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1050.0)
        self._animation.setDuration(1050)
        self._animation.valueChanged.connect(self._advance)
        self._animation.finished.connect(self.dismiss)

    def play(self) -> None:
        self.show()
        self.raise_()
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self._animation.start()

    def dismiss(self) -> None:
        self._animation.stop()
        self.parentWidget().removeEventFilter(self)
        restore_focus = self.hasFocus() and self._previous_focus is not None
        self.hide()
        if restore_focus and isValid(self._previous_focus):
            self._previous_focus.setFocus(Qt.FocusReason.OtherFocusReason)
        self.deleteLater()

    def _advance(self, time: float) -> None:
        self._ms = time
        self.update()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            event.accept()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        self.dismiss()
        event.accept()

    def _background(self) -> QPixmap:
        if self._backdrop.size() != self.size():
            self._backdrop = QPixmap(self.size())
            gradient = QRadialGradient(0, 0, 1)
            for stop, color in zip((0, .28, .62, 1), self._colors):
                gradient.setColorAt(stop, QColor(color))
            with QPainter(self._backdrop) as painter:
                painter.translate(self.width() / 2, self.height() * .4625)
                painter.scale(self.width() * .55, self.height() * .65)
                painter.fillRect(QRectF(-1, -1, 2, 2), gradient)
        return self._backdrop

    def paintEvent(self, event):
        t = self._ms
        veil = 1 - _phase(t, 836, 1050)
        opacity = veil * _phase(t, 0, 160) * (1 - _phase(t, 718, 882))
        with QPainter(self) as painter:
            parent = self.parentWidget()
            radius = window_radius(self._palette)
            if parent is not None and (parent.isMaximized() or parent.isFullScreen()):
                radius = 0
            if radius:
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(self.rect()), radius, radius)
                painter.setClipPath(clip)
            painter.setOpacity(veil)
            painter.drawPixmap(0, 0, self._background())
            if not opacity:
                return

            # The 6 x 6 sheet contains only the moving mark at 60 fps.
            # Hold its final frame while the live widgets fade into view.
            frame = min(35, round(t * .06))
            cell = self._sheet.width() // 6
            source = QRectF(frame % 6 * cell, frame // 6 * cell, cell, cell)
            arrival = _phase(t, 0, 420)
            size = 165 * (.965 + .035 * arrival)
            center_y = -22 + 4.75 * (1 - arrival)
            target = QRectF(-size / 2, center_y - size / 2, size, size)
            painter.translate(self.width() / 2, self.height() / 2)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setOpacity(opacity)
            painter.drawPixmap(target, self._sheet, source)

            reveal = _phase(t, 240, 490)
            painter.setOpacity(opacity * reveal)
            left = -self._wordmark.deviceIndependentSize().width() / 2
            painter.drawPixmap(QPointF(left, 47.75 + 4.5 * (1 - reveal)), self._wordmark)
