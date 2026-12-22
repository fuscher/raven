"""Transient visual feedback rendered directly onto the Hunt overlay."""

import re
from functools import lru_cache
from random import Random
from dataclasses import dataclass
from time import monotonic

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPen

from .quick_marks import MARK_SIZE_DEFAULT, QuickMark
from .status_mark import system_animations_enabled
from .theme import PALETTES, active_palette


@dataclass(frozen=True)
class Notice:
    text: str
    short: str
    duration: int
    warning: bool = False


OUTSIDE = Notice("光标不在地图内", "地图外", 1200, warning=True)
MISSING = Notice("附近没有标点", "附近无点", 1200, warning=True)
LIMIT = Notice("标点数量已达上限", "已达上限", 1500, warning=True)
EMPTY = Notice("暂无标点", "暂无标点", 1000)

INK = "#151310"
IVORY = "#E9E1D2"
GOLD = "#D6AB68"
VERMILION = "#D98770"


@lru_cache(maxsize=1)
def ink_half():
    """One deterministic worn edge, with a solid inner strip for the text."""
    rng = Random(431)
    half = QImage(240, 48, QImage.Format_ARGB32_Premultiplied)
    half.fill(Qt.transparent)
    with QPainter(half) as p:
        shade = QLinearGradient(0, 0, 0, 48)
        for y, color in ((0, "#ed100f0d"), (.13, "#dc1b1916"), (.5, "#d6" + INK[1:]),
                         (.9, "#e40f0e0c"), (1, "#f00c0b09")):
            shade.setColorAt(y, QColor(color))
        p.fillRect(half.rect(), shade)
        for y in (4, 42):
            p.fillRect(0, y - 1, 240, 3, QColor(5, 5, 4, 178))
            p.fillRect(0, y, 240, 1, QColor(175, 147, 93, 166))
            p.fillRect(0, y + 2, 240, 1, QColor(217, 195, 139, 62))
            for _ in range(72):
                p.fillRect(rng.randrange(240), y, rng.randint(1, 6), 1,
                           QColor(20, 17, 12, rng.randint(40, 170)))
        # Broken flakes in several sizes, concentrated at the outer end.
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        p.setPen(Qt.NoPen)
        for _ in range(185):
            x, y = rng.uniform(0, 139), rng.uniform(-2, 50)
            r = rng.uniform(.7, 6.5) * (1 - x / 162)
            p.setBrush(QColor(0, 0, 0, rng.randint(110, 250)))
            for _ in range(11):
                d = r * rng.uniform(.16, .72)
                p.drawEllipse(QPointF(x + rng.uniform(-r, r), y + rng.uniform(-r, r)), d, d * 1.15)
        for _ in range(62):
            x, y = rng.uniform(0, 225), rng.choice((0, 47))
            p.fillRect(QRectF(x, y - rng.uniform(0, 2), rng.uniform(1, 7), rng.uniform(1, 3)),
                       QColor(0, 0, 0, rng.randint(85, 255)))
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        fade = QLinearGradient(0, 0, 150, 0)
        for pos, alpha in ((0, 0), (.18, 36), (.52, 135), (.84, 239), (1, 255)):
            fade.setColorAt(pos, QColor(0, 0, 0, alpha))
        p.fillRect(half.rect(), fade)
    return half


@lru_cache(maxsize=12)
def banner_plate(width, height, edge):
    """Mirror the ink itself so the left and right halves match pixel for pixel."""
    texture = ink_half()
    plate = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    plate.fill(Qt.transparent)
    half = (width + 1) // 2
    with QPainter(plate) as p:
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, edge, height), texture, QRectF(0, 0, 150, 48))
        p.drawImage(QRectF(edge, 0, half - edge, height), texture, QRectF(150, 0, 90, 48))
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.translate(width, 0)
        p.scale(-1, 1)
        p.drawImage(0, 0, plate.copy(0, 0, width // 2, height))
    return plate


def now_ms():
    return int(monotonic() * 1000)


class BadgeStyle(QObject):
    """Preview and overlay use the same logical geometry, independent of map zoom."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.palette = active_palette()
        self.size_scale = MARK_SIZE_DEFAULT / 100

    @staticmethod
    def font():
        font = QFont()
        font.setPixelSize(12)
        font.setWeight(QFont.DemiBold)
        return font

    @property
    def accent(self):
        return "#63d6bf" if self.palette == PALETTES["atlas"] else self.palette.accent

    def plate(self):
        color = QColor("#152321" if self.palette == PALETTES["atlas"] else self.palette.panel)
        color.setAlpha(238)
        return color

    @staticmethod
    def badge_rect(metrics, number):
        width = max(22, metrics.horizontalAdvance(number) + 8)
        return QRectF(-width / 2, -11, width, 22)

    def hit(self, metrics, number, dx, dy):
        # Distance to the horizontal center line of the capsule, with a minimum
        # 14 px radius so small marks stay easy to remove.
        half_line = (self.badge_rect(metrics, number).width() / 2 - 11) * self.size_scale
        radius = max(14, 11 * self.size_scale + 3)
        return max(0, abs(dx) - half_line) ** 2 + dy ** 2 <= radius ** 2

    def draw(self, painter, center, number, highlight=False, scale=1, opacity=1, removing=False, pulse=None):
        rect = self.badge_rect(painter.fontMetrics(), number)
        accent = QColor("#ffa36c" if removing else self.accent)
        painter.save()
        painter.translate(center)
        painter.scale(self.size_scale, self.size_scale)
        if pulse is not None:
            radius = 12 + 10 * (1 - (1 - pulse) ** 2)
            painter.setOpacity(1 - pulse)
            painter.setPen(QPen(accent, 1.6))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(), radius, radius)
        painter.setOpacity(opacity)
        painter.scale(scale, scale)
        painter.setPen(QPen(QColor("#101319"), 3.5))
        painter.setBrush(accent if highlight else self.plate())
        painter.drawRoundedRect(rect, 11, 11)
        painter.setPen(QPen(accent, 1.5))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, 11, 11)
        painter.setPen(QColor("#101519" if highlight else "#fafbfc"))
        painter.drawText(rect, Qt.AlignCenter, number)
        painter.restore()


class MarkFeedback(BadgeStyle):
    """A single replaceable notice, independent point effects and one wake-up timer."""

    PULSE = 350
    REMOVE = 200
    EMPHASIS = 1700
    FADE_IN = 120
    FADE_OUT = 200

    def __init__(self, overlay):
        super().__init__(overlay)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.advance)
        self.added: dict[str, int] = {}
        self.removed: dict[QuickMark, int] = {}
        self.latest = None
        self.notice = None
        self.point = None
        self.start = self.end = 0
        self.animate = False

    def clear(self):
        self.timer.stop()
        self.added.clear()
        self.removed.clear()
        self.latest = self.notice = self.point = None

    def add(self, mark):
        self.latest = mark.id
        self.added[mark.id] = now_ms()
        number = str(mark.number)
        self.show(Notice(f"已添加标点 {number}", f"添加 {number}", 1000), QPointF(mark.x, mark.y))

    def remove(self, mark):
        self.added.pop(mark.id, None)
        if self.latest == mark.id:
            self.latest = None
        self.removed[mark] = now_ms()
        number = str(mark.number)
        self.show(Notice(f"已移除标点 {number}", f"移除 {number}", 1000), QPointF(mark.x, mark.y))

    def cleared(self, count):
        self.added.clear()
        self.removed.clear()
        self.latest = None
        self.show(Notice(f"已清空 {count} 个标点", f"清空 {count}", 1200) if count else EMPTY)

    def show(self, notice, point=None):
        t = now_ms()
        self.animate = system_animations_enabled()
        if not self.animate:
            self.removed.clear()
        if not self.notice or t >= self.end:
            self.start = t
        self.notice = notice
        self.point = point
        self.end = t + max(1, notice.duration)
        self.advance()

    def advance(self):
        # Sleep through static holds. Only the transitions need frame updates.
        t = now_ms()
        waits = []
        if self.notice:
            remaining = self.end - t
            if remaining <= 0:
                self.notice = self.point = None
            elif not self.animate:
                waits.append(remaining)
            elif t - self.start < self.FADE_IN or remaining <= self.FADE_OUT:
                waits.append(min(16, remaining))
            else:
                waits.append(remaining - self.FADE_OUT)
        for key, start in list(self.added.items()):
            age = t - start
            if self.animate and age < self.PULSE:
                waits.append(16)
            elif key == self.latest and age < self.EMPHASIS:
                waits.append(self.EMPHASIS - age)
            else:
                del self.added[key]
                if key == self.latest:
                    self.latest = None
        for mark, start in list(self.removed.items()):
            if t - start >= self.REMOVE:
                del self.removed[mark]
            else:
                waits.append(16)
        if waits:
            self.timer.start(min(waits))
        else:
            self.timer.stop()
        self.parent().update()

    def local(self, point):
        overlay = self.parent()
        pos = overlay.screen_point(point)
        return None if pos is None else pos - QPointF(overlay.geometry().topLeft())

    def paint_marks(self, painter, marks):
        if not marks and not self.removed:
            return
        t = now_ms()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(self.font())
        for mark, start in self.removed.items():
            progress = min(1, (t - start) / self.REMOVE)
            self.paint_badge(painter, mark, 1 - 0.65 * progress, 1 - progress, removing=True)
        for mark in marks:
            age = t - self.added[mark.id] if mark.id in self.added else self.PULSE
            if self.animate and age < self.PULSE:
                self.paint_badge(painter, mark, 1 - 0.4 * max(0, 1 - age / 120) ** 2,
                                 min(1, age / 120), pulse=age / self.PULSE)
            else:
                self.paint_badge(painter, mark)
        painter.restore()

    def paint_badge(self, painter, mark, scale=1, opacity=1, *, removing=False, pulse=None):
        center = self.local(QPointF(mark.x, mark.y))
        if center is not None:
            self.draw(painter, center, str(mark.number), mark.id == self.latest, scale, opacity, removing, pulse)

    def notice_rect(self, width, height):
        overlay = self.parent()
        gap = min(20, max(2, (overlay.height() - height * 2) // 4))
        x = (overlay.width() - width) / 2
        top = QRectF(x, gap, width, height)
        bottom = QRectF(x, overlay.height() - gap - height, width, height)
        controls = []
        if overlay.editing:
            controls = [QRectF(overlay.controls.geometry()), QRectF(overlay.grip.geometry())]
        point = self.local(self.point) if self.point is not None else None
        radius = 23 * self.size_scale
        target = (QRectF(point.x() - radius, point.y() - radius, 2 * radius, 2 * radius)
                  if point is not None else QRectF())

        def score(box):
            # The toolbar is drawn above us. Avoid it first, then the active point.
            return (any(box.intersects(r) for r in controls), box.intersects(target),
                    box.intersected(target).height())

        if score(top) != score(bottom):
            return min((top, bottom), key=score)
        if self.latest and point is None:
            latest = next((m for m in overlay.quick_marks if m.id == self.latest), None)
            if latest:
                pos = self.local(QPointF(latest.x, latest.y))
                if pos is not None and top.adjusted(-radius, -radius, radius, radius).contains(pos):
                    return bottom
        return top

    @staticmethod
    def banner_runs(font, text):
        number_font = QFont(font)
        number_font.setFamilies(["Georgia", "Times New Roman"])
        number_font.setPixelSize(font.pixelSize() + 1)
        runs = []
        for part in re.split(r"(\d+)", text):
            if part:
                face = number_font if part.isdigit() else font
                runs.append((part, face, QFontMetricsF(face).horizontalAdvance(part)))
        return runs

    def banner_layout(self, font):
        overlay = self.parent()
        width = overlay.width()
        low = overlay.height() < 128
        available = width - 8
        if width >= 1000:
            ratio, height, size, spacing = .65, 50, 20, 3
        elif width >= 600:
            ratio, height, size, spacing = .70, 46, 18, 2.5
        elif width >= 400:
            ratio, height, size, spacing = .75, 42, 16, 2
        elif width >= 300:
            ratio, height, size, spacing = .80, 38, 15, 1.5
        else:
            ratio, height, size, spacing = .80, 32, 14, 1
        if low:
            height, size, spacing = 24, min(13, size), 0

        if overlay.editing:
            toolbar = QRectF(overlay.controls.geometry())
            grip = QRectF(overlay.grip.geometry())
            above, below = toolbar.top(), overlay.height() - toolbar.bottom()
            # A shallow window can leave less than a full banner on either side.
            height = min(height, max(above, below) - 2)
            if above < height + 2 and grip.top() - toolbar.bottom() < height + 2:
                available -= overlay.grip.width()

        if width >= 300 and not low:
            font.setFamilies(["Source Han Serif SC", "STSong", "SimSun"])
            font.setWeight(QFont.Normal)
            font.setStyleStrategy(QFont.PreferAntialias)
        else:
            font.setWeight(QFont.DemiBold)
        font.setPixelSize(size)
        font.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
        font.setWordSpacing(spacing * 1.5)
        text = self.notice.text

        def measure():
            return sum(advance for _, _, advance in self.banner_runs(font, text))

        text_width = measure()
        if text_width + 20 > available:
            font.setLetterSpacing(QFont.AbsoluteSpacing, 0)
            font.setWordSpacing(0)
            font.setPixelSize(12)
            text_width = measure()
            if text_width + 14 > available:
                text = self.notice.short
                text_width = measure()
            if text_width + 8 > available:
                font.setPixelSize(10)
                text_width = measure()
        width = min(available, max(round(width * ratio), round(text_width) + 24))
        box = self.notice_rect(width, height)
        if overlay.editing and (box.intersects(toolbar) or box.intersects(grip)):
            if above >= height + 2:
                box.moveTop(min(20, above - height - 2))
            else:
                box.moveTop(toolbar.bottom() + 2)
                if box.intersects(grip):
                    box.moveRight(grip.left() - 2)
        return box, text

    def paint_notice(self, painter):
        notice = self.notice
        if not notice:
            return
        t = now_ms()
        painter.save()
        if self.animate:
            painter.setOpacity(max(0, min(1, (t - self.start) / self.FADE_IN, (self.end - t) / self.FADE_OUT)))
        font = QFont(painter.font())
        box, text = self.banner_layout(font)
        runs = self.banner_runs(font, text)
        width = sum(advance for _, _, advance in runs)
        # Keep the full action and number together even in the smallest editor.
        scale = min(1.0, (box.width() - 8) / max(1, width))
        edge = max(1, min(round(box.width() * .33), int((box.width() - width * scale - 6) / 2)))
        painter.drawImage(box, banner_plate(round(box.width()), round(box.height()), edge))

        painter.translate(box.center().x(), 0)
        painter.scale(scale, 1)
        x = -width / 2
        metrics = QFontMetricsF(font)
        baseline = round(box.center().y() + (metrics.ascent() - metrics.descent()) / 2)
        color = VERMILION if notice.warning else IVORY
        for part, face, advance in runs:
            painter.setFont(face)
            painter.setPen(QColor(0, 0, 0, 165))
            painter.drawText(QPointF(x, baseline + 1), part)
            painter.setPen(QColor(GOLD if part.isdigit() else color))
            painter.drawText(QPointF(x, baseline), part)
            x += advance
        painter.restore()
