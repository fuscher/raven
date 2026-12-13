"""Presentation of the library index and the selected entry."""
from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QWidget

from . import ASSETS_DIR
from .theme import PALETTES, glyph

# Sections whose subject is the bayou itself; the photographic plate belongs
# there.  Cards, tools and traits read better against drawn cartography.
PHOTO_SECTIONS = {"首领", "怪物", "野外目标", "基础机制"}


def section_icon(section):
    if section.endswith("特质"):
        return "trait"
    if section in ("怪物", "野外目标"):
        return "beast"
    if section in ("工具", "消耗品", "塔罗牌"):
        return "item"
    return {"首领": "boss", "基础机制": "book"}.get(section, "diamond")


def font(size, bold=False, family="Microsoft YaHei UI"):
    result = QFont(family)
    result.setPixelSize(size)
    result.setBold(bold)
    return result


def line(painter, rect, label, face, color):
    painter.setPen(QColor(color))
    painter.setFont(face)
    width = max(0, rect.width())
    text = QFontMetrics(face).elidedText(label, Qt.TextElideMode.ElideRight, width)
    painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


class EntryDelegate(QStyledItemDelegate):
    """Two-line index rows for copper/atlas, a denser single-line scan for signal."""

    def __init__(self, window):
        super().__init__(window.entries)
        self.window = window

    def sizeHint(self, option, index):
        return QSize(100, 42 if self.window.theme == "signal" else 58)

    def paint(self, painter, option, index):
        card = self.window.matches[index.row()]
        theme = self.window.theme
        colors = PALETTES[theme]
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        saved = card.id in self.window.preferences.favorites
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = option.rect.adjusted(0, 1, -2, -1)
        painter.translate(box.topLeft())
        w, h = box.width(), box.height()
        radius = min(colors.radius_sm, max(2, h // 4))
        painter.setPen(Qt.PenStyle.NoPen)
        if selected or hovered:
            painter.setBrush(QColor(colors.selected if selected else colors.hover))
            painter.drawRoundedRect(0, 0, w, h, radius, radius)
        if selected:
            painter.setBrush(QColor(colors.accent))
            painter.drawRoundedRect(3, 8, 3, h - 16, 1, 1)
        primary = colors.text if not selected else colors.accent
        secondary = colors.muted
        icon_color = colors.accent if selected else colors.muted
        star_space = 26 if saved else 8
        if saved:
            glyph("star", colors.accent, True).paint(painter, w - 23, h // 2 - 7, 13, 13)
        if theme == "signal":
            glyph(section_icon(card.section), icon_color).paint(painter, 13, h // 2 - 7, 14, 14)
            end = w - star_space
            line(painter, QRect(35, 0, max(40, end - 35), h), card.name, font(14, selected), primary)
            english_width = min(150, max(0, int(w * 0.36)))
            if w > 300:
                face = font(11)
                label = QFontMetrics(face).elidedText(
                    card.english_name, Qt.TextElideMode.ElideRight, english_width)
                painter.setPen(QColor(secondary))
                painter.setFont(face)
                painter.drawText(QRect(w - star_space - english_width, 0, english_width, h),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, label)
        else:
            glyph(section_icon(card.section), icon_color).paint(painter, 14, h // 2 - 9, 18, 18)
            end = w - star_space
            line(painter, QRect(42, 5, max(30, end - 42), 24), card.name, font(15, selected), primary)
            line(painter, QRect(42, 29, max(30, end - 42), 22), card.english_name, font(12), secondary)
        painter.restore()


class EntryBanner(QWidget):
    """Draw the heading inside a bounded area, even for long bilingual names."""

    def __init__(self, preview_theme=None):
        super().__init__()
        self.card = None
        self.preview_theme = preview_theme
        self.art = QPixmap()

    def set_card(self, card):
        self.card = card
        self.setAccessibleName(f"{card.section} · {card.name} · {card.english_name}")
        self.setToolTip(self.accessibleName())
        self.update()

    # -- painting ---------------------------------------------------------
    def paintEvent(self, event):
        if not self.card and not self.preview_theme:
            return
        theme = self.preview_theme or self.window().theme
        colors = PALETTES[theme]
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing
                               | QPainter.RenderHint.SmoothPixmapTransform
                               | QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), colors.radius, colors.radius)
        painter.setClipPath(clip)
        photo = bool(self.card and theme == "copper" and self.card.section in PHOTO_SECTIONS)
        if photo:
            self.paint_photo(painter, colors, w, h)
        else:
            self.paint_backdrop(painter, colors, theme, w, h,
                                self.card.section if self.card else "")
        if self.preview_theme:
            painter.end()
            return

        small = h < 112
        x = 16 if small else 24
        # Keep a calm field on the right for the cartographic motif.
        reserve = 74 if small else 112
        space = max(60, w - x - reserve)
        title = self.card.name
        title_size = 22 if small else 31
        while title_size > 17 and QFontMetrics(font(title_size, True)).horizontalAdvance(title) > space:
            title_size -= 1
        if small:
            label_y, title_y, english_y = 9, 20, h - 26
            section_face = font(11, True)
            english_face = font(11)
        else:
            label_y, title_y, english_y = 18, 34, h - 34
            section_face = font(12, True)
            english_face = font(13, False, "Georgia" if theme != "signal" else "Microsoft YaHei UI")

        glyph(section_icon(self.card.section), colors.accent).paint(painter, x, label_y + 1, 13, 13)
        line(painter, QRect(x + 19, label_y - 2, space - 19, 19), self.card.section,
             section_face, colors.accent)
        line(painter, QRect(x, title_y, space, title_size + 12), title,
             font(title_size, True), colors.text)
        line(painter, QRect(x, english_y, space, 20), self.card.english_name,
             english_face, colors.muted if theme != "copper" else "#d8c9b6")
        painter.end()

    def paint_photo(self, painter, colors, w, h):
        if self.art.isNull():
            self.art = QPixmap(str(ASSETS_DIR / "bayou.png"))
        if not self.art.isNull():
            scale = max(w / self.art.width(), h / self.art.height())
            width, height = w / scale, h / scale
            source = QRectF((self.art.width() - width) * .73,
                            (self.art.height() - height) * .24, width, height)
            painter.drawPixmap(QRectF(0, 0, w, h), self.art, source)
        shade = QLinearGradient(0, 0, w, 0)
        shade.setColorAt(0, QColor(11, 12, 13, 224))
        shade.setColorAt(.45, QColor(11, 12, 13, 186))
        shade.setColorAt(.78, QColor(11, 12, 13, 24))
        shade.setColorAt(1, QColor(11, 12, 13, 0))
        painter.fillRect(QRectF(0, 0, w, h), shade)
        rule = QLinearGradient(0, h - 2, w, h - 2)
        rule.setColorAt(0, QColor(colors.accent))
        rule.setColorAt(.35, QColor(colors.accent))
        rule.setColorAt(1, Qt.GlobalColor.transparent)
        painter.fillRect(QRectF(0, h - 1, w, 1), rule)

    def paint_backdrop(self, painter, colors, theme, w, h, section):
        """Drawn cartography: the identity for every non-photographic section."""
        base = QColor(colors.panel_alt if theme != "atlas" else colors.accent_soft)
        painter.fillRect(QRectF(0, 0, w, h), base)
        faint = QColor(colors.accent)
        faint.setAlpha(46)
        strong = QColor(colors.accent)
        strong.setAlpha(90)
        painter.setPen(QPen(faint, 1))
        if theme == "atlas":
            # topographic contours
            for i in range(9):
                path = QPainterPath()
                for j in range(0, 96):
                    a = j * pi / 48
                    r = 30 + 13 * i + sin(2.4 * a + i * .55) * 18 + cos(5 * a) * 7
                    point = QPointF(w * .84 + r * cos(a) * 1.7, h * .5 + r * sin(a) * 1.35)
                    path.moveTo(point) if j == 0 else path.lineTo(point)
                painter.drawPath(path)
            painter.setPen(QPen(strong, 1))
            painter.drawLine(int(w * .62), 0, int(w * .62), h)
        elif theme == "signal":
            # survey grid with a quiet acquisition band
            step = 16
            for x in range(int(w * .52), w + step, step):
                painter.drawLine(x, 0, x, h)
            for y in range(0, h + step, step):
                painter.drawLine(int(w * .52), y, w, y)
            painter.setPen(QPen(strong, 1))
            painter.drawLine(int(w * .52), h // 2, w, h // 2)
            painter.drawLine(int(w * .82), 0, int(w * .82), h)
            painter.drawEllipse(QPointF(w * .82, h / 2), 18, 18)
            painter.drawEllipse(QPointF(w * .82, h / 2), 30, 30)
        else:
            # marsh contours, drawn as loose horizontal soundings
            for i in range(7):
                path = QPainterPath()
                y = h * .18 + i * h * .11
                for j in range(0, 80):
                    px = w * .46 + j * (w * .56) / 80
                    py = y + sin(j * .19 + i * .8) * (5 + i)
                    path.moveTo(px, py) if j == 0 else path.lineTo(px, py)
                painter.drawPath(path)
        if section == "塔罗牌":
            painter.save()
            painter.translate(w * .83, h / 2)
            painter.setPen(QPen(strong, 1))
            for angle, dx in ((-14, -13), (9, 12)):
                painter.save()
                painter.rotate(angle)
                painter.drawRoundedRect(QRectF(dx - 15, -h * .32, 30, h * .64), 3, 3)
                painter.restore()
            painter.restore()
        # a low-contrast section mark anchors the right edge
        painter.setOpacity(.16)
        size = int(min(h * .62, 68))
        glyph(section_icon(section), colors.accent).paint(
            painter, w - size - 18, h // 2 - size // 2, size, size)
        painter.setOpacity(1)
        # readable field behind the text
        fade = QLinearGradient(0, 0, w * .78, 0)
        fade.setColorAt(0, QColor(base.red(), base.green(), base.blue(), 245))
        fade.setColorAt(.55, QColor(base.red(), base.green(), base.blue(), 208))
        fade.setColorAt(1, QColor(base.red(), base.green(), base.blue(), 0))
        painter.fillRect(QRectF(0, 0, w, h), fade)
        painter.fillRect(QRectF(0, h - 1, w, 1), faint)
