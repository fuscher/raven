"""Native status glyph and status line for background image caching.

The glyph borrows the visual language of React Bits' StatusMark -- dashed
idle ring, determinate or indeterminate progress arc, drawn check/cross and a
small settle pulse -- but paints everything with Qt so RAVEN keeps its single
PySide6 dependency.
"""
from __future__ import annotations

import ctypes
import math
import sys
from typing import Iterable

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    QTimer,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsOpacityEffect, QHBoxLayout, QLabel, QProgressBar, QSizePolicy, QWidget

STATUSES = ("pending", "running", "done", "failed", "cancelled")
TERMINAL_STATUSES = ("done", "failed", "cancelled")
IDLE_DASH = 0.3
SPI_GETCLIENTAREAANIMATION = 0x1042

CHECK_POINTS = ((7.5, 12.25), (10.5, 15.25), (16.75, 8.75))
CROSS_POINTS = (
    ((8.5, 8.5), (15.5, 15.5)),
    ((15.5, 8.5), (8.5, 15.5)),
)


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def normalize_progress(value) -> float | None:
    """Return a finite progress in 0..1, or None for indeterminate work."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return clamp01(number)


def system_animations_enabled() -> bool:
    """Honor the Windows client-area animation setting when available."""
    if sys.platform != "win32":
        return True
    try:
        from ctypes import wintypes

        enabled = wintypes.BOOL()
        if ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0
        ):
            return bool(enabled.value)
    except (AttributeError, OSError, ValueError):
        pass
    return True


def _stop_animation(animation: QVariantAnimation) -> None:
    if animation.state() != QAbstractAnimation.State.Stopped:
        animation.stop()


def _partial_path(polylines: Iterable[Iterable[tuple[float, float]]],
                   fraction: float) -> QPainterPath:
    """Draw the leading fraction of one or more open polylines."""
    fraction = clamp01(fraction)
    lines = [tuple(points) for points in polylines]
    segments = []
    total = 0.0
    for points in lines:
        lengths = []
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            length = math.hypot(x2 - x1, y2 - y1)
            lengths.append(length)
            total += length
        segments.append(lengths)

    remaining = total * fraction
    path = QPainterPath()
    if remaining <= 0 or not lines:
        return path
    for points, lengths in zip(lines, segments):
        if remaining <= 0:
            break
        if not points:
            continue
        path.moveTo(*points[0])
        for (start, end), length in zip(zip(points, points[1:]), lengths):
            if remaining <= 0:
                break
            if remaining >= length:
                path.lineTo(*end)
                remaining -= length
                continue
            ratio = remaining / length if length > 0 else 0.0
            path.lineTo(start[0] + (end[0] - start[0]) * ratio,
                        start[1] + (end[1] - start[1]) * ratio)
            remaining = 0.0
            break
    return path


class StatusGlyph(QWidget):
    """A 16px animated state glyph painted on a 24-unit design grid."""

    def __init__(self, parent: QWidget | int | None = None, *, size: int = 16,
                 stroke_width: float = 2.0, dashes: int = 8,
                 arc_length: float = 0.68, fill_opacity: float = 0.06,
                 spin_duration: int = 1100, arc_duration: int = 240,
                 draw_duration: int = 240, morph_duration: int = 300,
                 settle_duration: int = 350):
        if isinstance(parent, int):
            size = parent
            parent = None
        super().__init__(parent)
        self._size = max(8, int(size))
        self.setFixedSize(self._size, self._size)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.stroke_width = float(stroke_width)
        self.dashes = max(1, int(dashes))
        self.arc_length = clamp01(arc_length)
        self.fill_opacity = clamp01(fill_opacity)
        self.spin_duration = max(1, int(spin_duration))
        self.arc_duration = max(0, int(arc_duration))
        self.draw_duration = max(0, int(draw_duration))
        self.morph_duration = max(0, int(morph_duration))
        self.settle_duration = max(0, int(settle_duration))

        self._accent = QColor("#e2ad71")
        self._success = QColor("#8fbf8f")
        self._danger = QColor("#cf6f62")
        self._text = QColor("#f2ece2")

        self.status = "pending"
        self.progress: float | None = None
        self._animations_enabled = True
        self._mode = 0.0
        self._target_mode = 0.0
        self._arc = 1.0
        self._target_arc = 1.0
        self._draw = 0.0
        self._scale = 1.0
        self._spin_angle = 0.0

        self._mode_anim = QVariantAnimation(self)
        self._mode_anim.valueChanged.connect(self._on_mode)
        self._arc_anim = QVariantAnimation(self)
        self._arc_anim.valueChanged.connect(self._on_arc)
        self._draw_anim = QVariantAnimation(self)
        self._draw_anim.valueChanged.connect(self._on_draw)
        self._spin_anim = QVariantAnimation(self)
        self._spin_anim.valueChanged.connect(self._on_spin)
        self._settle_anim = QVariantAnimation(self)
        self._settle_anim.valueChanged.connect(self._on_settle)
        self._animations = (
            self._mode_anim, self._arc_anim, self._draw_anim,
            self._spin_anim, self._settle_anim,
        )

    def sizeHint(self) -> QSize:
        return QSize(self._size, self._size)

    @property
    def animations_enabled(self) -> bool:
        return self._animations_enabled

    @property
    def is_animating(self) -> bool:
        return any(
            animation.state() == QAbstractAnimation.State.Running
            for animation in self._animations
        )

    def state_color(self) -> QColor:
        if self.status == "done":
            return QColor(self._success)
        if self.status in ("failed", "cancelled"):
            return QColor(self._danger)
        if self.status == "running":
            return QColor(self._accent)
        return QColor(self._text)

    def set_colors(self, accent: str | QColor, success: str | QColor,
                   danger: str | QColor, text: str | QColor) -> None:
        self._accent = QColor(accent)
        self._success = QColor(success)
        self._danger = QColor(danger)
        self._text = QColor(text)
        self.update()

    def set_animations_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._animations_enabled:
            return
        self._animations_enabled = enabled
        if not enabled:
            self._finish_visual_state()
        else:
            self._resume_animations()

    def set_state(self, status: str, progress: float | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"Unknown status: {status}")
        normalized = normalize_progress(progress) if status == "running" else None
        previous = self.status
        self.status = status
        self.progress = normalized

        if status == "running":
            self._target_mode = 1.0
            self._target_arc = self.arc_length if normalized is None else normalized
        else:
            self._target_mode = 1.0 if status in ("done", "failed") else 0.0
            self._target_arc = 1.0

        terminal = status in TERMINAL_STATUSES
        entering_terminal = terminal and previous != status
        if entering_terminal:
            self._draw = 0.0
        elif not terminal:
            self._draw = 0.0

        if not self._animations_enabled:
            self._finish_visual_state()
            return

        if terminal:
            if entering_terminal:
                self._animate(self._draw_anim, 0.0, 1.0,
                              self.draw_duration, QEasingCurve.Type.OutCubic)
                if status in ("done", "failed"):
                    self._animate(self._settle_anim, 0.0, 1.0,
                                  self.settle_duration, QEasingCurve.Type.Linear)
                else:
                    _stop_animation(self._settle_anim)
                    self._scale = 1.0
        else:
            _stop_animation(self._draw_anim)
            _stop_animation(self._settle_anim)
            self._scale = 1.0

        if abs(self._mode - self._target_mode) > 1e-4:
            self._animate(self._mode_anim, self._mode, self._target_mode,
                          self.morph_duration, QEasingCurve.Type.InOutCubic)
        else:
            _stop_animation(self._mode_anim)
            self._mode = self._target_mode

        if abs(self._arc - self._target_arc) > 1e-4:
            self._animate(self._arc_anim, self._arc, self._target_arc,
                          self.arc_duration, QEasingCurve.Type.OutCubic)
        else:
            _stop_animation(self._arc_anim)
            self._arc = self._target_arc

        if status == "running" and normalized is None:
            self._start_spin()
        else:
            _stop_animation(self._spin_anim)
            self._spin_angle = 0.0
        self.update()

    def clear(self) -> None:
        for animation in self._animations:
            _stop_animation(animation)
        self.status = "pending"
        self.progress = None
        self._target_mode = 0.0
        self._target_arc = 1.0
        self._mode = 0.0
        self._arc = 1.0
        self._draw = 0.0
        self._scale = 1.0
        self._spin_angle = 0.0
        self.update()

    def suspend_animations(self) -> None:
        self._finish_visual_state()

    def resume_animations(self) -> None:
        self._resume_animations()

    def _animate(self, animation: QVariantAnimation, start: float, end: float,
                 duration: int, easing: QEasingCurve.Type) -> None:
        animation.stop()
        animation.setStartValue(float(start))
        animation.setEndValue(float(end))
        animation.setDuration(duration)
        animation.setEasingCurve(easing)
        animation.start()

    def _start_spin(self) -> None:
        if self._spin_anim.state() == QAbstractAnimation.State.Running:
            return
        self._spin_anim.stop()
        self._spin_angle = 0.0
        self._spin_anim.setStartValue(0.0)
        self._spin_anim.setEndValue(360.0)
        self._spin_anim.setDuration(self.spin_duration)
        self._spin_anim.setLoopCount(-1)
        self._spin_anim.setEasingCurve(QEasingCurve.Type.Linear)
        self._spin_anim.start()

    def _resume_animations(self) -> None:
        if (self._animations_enabled and self.status == "running"
                and self.progress is None):
            self._start_spin()

    def _finish_visual_state(self) -> None:
        for animation in self._animations:
            _stop_animation(animation)
        self._mode = self._target_mode
        self._arc = self._target_arc
        self._draw = 1.0 if self.status in TERMINAL_STATUSES else 0.0
        self._scale = 1.0
        self._spin_angle = 0.0
        self.update()

    def _on_mode(self, value) -> None:
        self._mode = clamp01(value)
        self.update()

    def _on_arc(self, value) -> None:
        self._arc = clamp01(value)
        self.update()

    def _on_draw(self, value) -> None:
        self._draw = clamp01(value)
        self.update()

    def _on_spin(self, value) -> None:
        self._spin_angle = float(value) % 360.0
        self.update()

    def _on_settle(self, value) -> None:
        t = clamp01(value)
        if t <= 0.25:
            self._scale = 1.0 - 0.12 * (t / 0.25)
        elif t <= 0.6:
            self._scale = 0.88 + 0.195 * ((t - 0.25) / 0.35)
        else:
            self._scale = 1.075 - 0.075 * ((t - 0.6) / 0.4)
        self.update()

    def hideEvent(self, event) -> None:
        self._finish_visual_state()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._resume_animations()

    def paintEvent(self, event) -> None:
        side = min(self.width(), self.height())
        if side <= 0:
            return
        color = self.state_color()
        mode = clamp01(self._mode)
        radius = 10.0 - self.stroke_width / 2.0
        box = QRectF(12.0 - radius, 12.0 - radius, 2.0 * radius, 2.0 * radius)

        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.translate(self.width() / 2.0, self.height() / 2.0)
            painter.scale(side / 24.0, side / 24.0)
            painter.translate(-12.0, -12.0)
            painter.translate(12.0, 12.0)
            painter.scale(self._scale, self._scale)
            painter.translate(-12.0, -12.0)

            if self.status == "running" and mode > 0.01:
                track = QColor(color)
                track.setAlphaF(0.2 * mode)
                painter.setPen(QPen(track, self.stroke_width))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(box)
            elif self.status in ("done", "failed") and mode > 0.01:
                wash = QColor(color)
                wash.setAlphaF(self.fill_opacity * mode)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(wash)
                painter.drawEllipse(box)

            circumference = 2.0 * math.pi * radius
            period = circumference / self.dashes
            dash = (IDLE_DASH * period
                    + (self._arc * circumference - IDLE_DASH * period) * mode)
            gap = ((1.0 - IDLE_DASH) * period
                   + ((1.0 - self._arc) * circumference
                      - (1.0 - IDLE_DASH) * period) * mode)
            dash = max(0.0, dash)
            gap = max(0.0, gap)
            if dash > 0.01 and circumference > 0:
                ring = QColor(color)
                ring.setAlphaF(min(1.0, 0.55 + 0.45 * mode))
                pen = QPen(ring, self.stroke_width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.save()
                painter.translate(12.0, 12.0)
                painter.rotate(-90.0 + self._spin_angle)
                arc_box = QRectF(-radius, -radius, 2.0 * radius, 2.0 * radius)
                position = 0.0
                step = dash + gap
                if step <= 0.001:
                    step = circumference
                while position < circumference - 0.001:
                    length = min(dash, circumference - position)
                    if length > 0.001:
                        start_angle = position / circumference * 360.0
                        sweep_angle = length / circumference * 360.0
                        painter.drawArc(
                            arc_box,
                            int(round(-start_angle * 16)),
                            int(round(-sweep_angle * 16)),
                        )
                    position += step
                painter.restore()

            if self.status in TERMINAL_STATUSES and self._draw > 0.0:
                mark = QColor(color)
                pen = QPen(mark, self.stroke_width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                if self.status == "done":
                    path = _partial_path((CHECK_POINTS,), self._draw)
                else:
                    path = _partial_path(CROSS_POINTS, self._draw)
                painter.drawPath(path)


class StatusLine(QWidget):
    """Status glyph plus wrapping text, hidden until a state is shown."""

    def __init__(self, parent: QWidget | None = None, *,
                 animations_enabled: bool | None = None):
        super().__init__(parent)
        self.setObjectName("statusLine")
        self.persistent = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self._glyph = StatusGlyph(self)
        if animations_enabled is None:
            animations_enabled = system_animations_enabled()
        self._glyph.set_animations_enabled(animations_enabled)
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.setInterval(3000)
        self._hold.timeout.connect(self._dismiss_done)
        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity)
        self._fade = QPropertyAnimation(self._opacity, b"opacity", self)
        self._fade.setDuration(300)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._fade.finished.connect(self.clear)

        self._label = QLabel()
        self._label.setObjectName("statusText")
        self._label.setTextFormat(Qt.TextFormat.PlainText)
        self._label.setWordWrap(True)
        self._label.setMinimumWidth(0)
        self._label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._track = QProgressBar()
        self._track.setObjectName("cacheTrack")
        self._track.setTextVisible(False)
        self._track.setFixedSize(84, 4)
        self._track.hide()
        self._count = QLabel()
        self._count.setObjectName("cacheCount")
        self._count.hide()

        self._accent = QColor("#e2ad71")
        self._success = QColor("#8fbf8f")
        self._danger = QColor("#cf6f62")
        self._text = QColor("#f2ece2")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        layout.addWidget(self._glyph, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._label, 1)
        layout.addWidget(self._track)
        layout.addWidget(self._count)
        layout.addStretch(0)
        self._apply_label_color()
        self.hide()

    @property
    def glyph(self) -> StatusGlyph:
        return self._glyph

    @property
    def status(self) -> str:
        return self._glyph.status

    @property
    def progress(self) -> float | None:
        return self._glyph.progress

    @property
    def animations_enabled(self) -> bool:
        return self._glyph.animations_enabled

    def set_animations_enabled(self, enabled: bool) -> None:
        self._glyph.set_animations_enabled(enabled)

    def set_colors(self, accent: str | QColor, success: str | QColor,
                   danger: str | QColor, text: str | QColor) -> None:
        self._accent = QColor(accent)
        self._success = QColor(success)
        self._danger = QColor(danger)
        self._text = QColor(text)
        self._glyph.set_colors(self._accent, self._success, self._danger, self._text)
        self._apply_label_color()

    def message(self) -> str:
        if not self._count.isHidden():
            return f"{self._label.text()}… {self._count.text()}"
        return self._label.text()

    def show_batch(self, title: str, done: int, total: int) -> None:
        fraction = normalize_progress(done / max(1, total))
        self._track.setRange(0, max(1, total))
        self._track.setValue(done)
        self._count.setText(f"{done} / {total}")
        self._show("running", title, fraction, batch=True)
        self.setAccessibleName(f"{self.message()}，{round(fraction * 100)}%")

    def show_progress(self, message: str, fraction: float | None = None) -> None:
        fraction = normalize_progress(fraction)
        self._show("running", str(message), fraction)
        if fraction is None:
            self.setAccessibleName(f"{message}，进行中")
        else:
            self.setAccessibleName(f"{message}，{round(fraction * 100)}%")

    def show_done(self, message: str) -> None:
        self._show("done", str(message))
        self.setAccessibleName(f"{message}，已完成")
        self._hold.start()

    def _dismiss_done(self) -> None:
        if self.animations_enabled:
            self._fade.start()
        else:
            self.clear()

    def _cancel_dismissal(self) -> None:
        self._hold.stop()
        self._fade.stop()
        self._opacity.setOpacity(1.0)

    def show_failed(self, message: str, *, persistent: bool = False) -> None:
        self._show("failed", str(message))
        self.persistent = persistent
        self.setAccessibleName(f"{message}，失败")

    def clear(self) -> None:
        self._cancel_dismissal()
        self.persistent = False
        self._glyph.clear()
        self._set_batch_layout(False)
        self._label.clear()
        self.setAccessibleName("")
        self.hide()

    def _set_batch_layout(self, batch: bool) -> None:
        if batch == (not self._count.isHidden()):
            return
        self._track.setVisible(batch)
        self._count.setVisible(batch)
        self._label.setWordWrap(not batch)
        layout = self.layout()
        layout.setStretch(1, 0 if batch else 1)
        layout.setStretch(4, 1 if batch else 0)
        layout.setAlignment(self._glyph, Qt.AlignVCenter if batch else Qt.AlignTop)

    def _show(self, status: str, message: str,
              progress: float | None = None, *, batch: bool = False) -> None:
        self._cancel_dismissal()
        self.persistent = False
        self._set_batch_layout(batch)
        self._label.setText(message)
        if self.isHidden():
            self.show()
        self._glyph.set_state(status, progress)
        self._apply_label_color()
        self.updateGeometry()

    def _apply_label_color(self) -> None:
        status = self._glyph.status
        if status == "running" and self._count.isHidden():
            color = self._accent
        elif status in ("failed", "cancelled"):
            color = self._danger
        else:
            color = self._text
        style = f"color: {color.name()};"
        if self._label.styleSheet() != style:
            self._label.setStyleSheet(style)

    def hideEvent(self, event) -> None:
        self._glyph.suspend_animations()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._glyph.resume_animations()
