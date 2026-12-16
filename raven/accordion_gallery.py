from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from .theme import PALETTES


@dataclass(frozen=True)
class AccordionGalleryItem:
    label: str
    image: str = ""
    link: str = ""
    alt: str = ""


def default_gallery_items(count: int = 12) -> tuple[AccordionGalleryItem, ...]:
    return tuple(AccordionGalleryItem(label=f"画廊 {index + 1:02d}") for index in range(count))


class AccordionPanel(QWidget):
    hovered = Signal(int)
    clicked = Signal(int)
    focused = Signal(int)
    navigate = Signal(int)

    def __init__(self, index: int, item: AccordionGalleryItem, radius: int, show_labels: bool,
                 parallax: float, tilt: float, parent=None):
        super().__init__(parent)
        self.index = index
        self.item = item
        self.radius = radius
        self.show_labels = show_labels
        self.parallax = parallax
        self.tilt = tilt
        self.active_amount = 0.0
        self.active_index = index
        self.accent_color = QColor(PALETTES["copper"].accent)
        self.overlay_color = QColor("#060010")
        self.text_color = QColor("#ffffff")
        self.image_pixmap = QPixmap(item.image) if item.image else QPixmap()
        display_name = f"{item.label} · {item.alt}".strip(" ·") if item.alt else item.label
        self.setMinimumWidth(1)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(display_name)
        self.setToolTip(display_name)

    def set_state(self, amount: float, active_index: int) -> None:
        amount = max(0.0, min(1.0, amount))
        if abs(amount - self.active_amount) < 0.001 and active_index == self.active_index:
            return
        self.active_amount = amount
        self.active_index = active_index
        self.update()

    def set_theme(self, palette) -> None:
        self.accent_color = QColor(palette.accent)
        self.overlay_color = QColor("#060010")
        self.text_color = QColor("#ffffff")
        self.update()

    def enterEvent(self, event):
        self.hovered.emit(self.index)
        super().enterEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.index)
            event.accept()
            return
        super().mousePressEvent(event)

    def focusInEvent(self, event):
        self.focused.emit(self.index)
        super().focusInEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            self.navigate.emit(-1)
            event.accept()
            return
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            self.navigate.emit(1)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self.index)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self.radius, self.radius)
        painter.setClipPath(path)

        if self.image_pixmap.isNull():
            self._paint_generated(painter, rect)
        else:
            self._paint_image(painter, rect)

        self._paint_overlay(painter, rect)
        if self.show_labels and self.active_amount > 0.01:
            self._paint_label(painter, rect)
        if self.active_amount < 0.99:
            self._paint_spine(painter, rect)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self.accent_color, 2))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), self.radius - 1, self.radius - 1)

    def _paint_image(self, painter: QPainter, rect: QRectF) -> None:
        scaled = self.image_pixmap.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        drift = max(-1.5, min(1.5, self.active_index - self.index))
        shift = drift * self.parallax * rect.width() * 0.06
        x = (self.width() - scaled.width()) / 2 - shift
        y = (self.height() - scaled.height()) / 2
        painter.drawPixmap(int(x), int(y), scaled)

    def _paint_generated(self, painter: QPainter, rect: QRectF) -> None:
        amount = self.active_amount
        hue = (self.index * 29 + 18) % 360
        saturation = int(38 + 112 * amount)
        value = int(58 + 36 * amount)
        top = QColor.fromHsv(hue, min(255, saturation), min(255, value))
        bottom = QColor.fromHsv((hue + 42) % 360, min(255, int(saturation * 0.78)),
                                max(28, int(value * 0.55)))
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, top)
        gradient.setColorAt(1.0, bottom)
        painter.fillRect(rect, gradient)

        drift = max(-1.5, min(1.5, self.active_index - self.index))
        shift = drift * self.parallax * rect.width() * 0.06
        tilt_scale = 1.0 - (1.0 - amount) * min(0.08, max(0.0, self.tilt) * 0.01)

        painter.save()
        painter.translate(rect.center())
        painter.scale(tilt_scale, 1.0)
        painter.translate(-rect.center())
        painter.translate(shift, 0)

        pen = QPen(QColor(255, 255, 255, 26 + int(24 * amount)), 1.2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        center = QPointF(
            rect.center().x() + ((self.index % 5) - 2) * rect.width() * 0.055,
            rect.center().y() + ((self.index % 3) - 1) * rect.height() * 0.04,
        )
        for ring in range(1, 6):
            radius = rect.width() * (0.10 + ring * 0.105) + rect.height() * 0.045
            painter.drawEllipse(center, radius, radius * 0.72)

        for line in range(-2, 4):
            y = rect.top() + (line + 2) * rect.height() / 6
            painter.drawLine(
                QPointF(rect.left() - 20, y),
                QPointF(rect.right() + 20, y - rect.width() * 0.12),
            )
        painter.restore()

        if rect.width() > 120:
            painter.save()
            painter.setOpacity(0.10 + 0.12 * amount)
            font = QFont(self.font())
            font.setPointSizeF(min(92.0, rect.width() * 0.16))
            font.setWeight(QFont.Weight.Bold)
            painter.setFont(font)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(
                rect.adjusted(14, 10, -14, -10),
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight,
                f"{self.index + 1:02d}",
            )
            painter.restore()

    def _paint_overlay(self, painter: QPainter, rect: QRectF) -> None:
        overlay = self.overlay_color
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, QColor(overlay.red(), overlay.green(), overlay.blue(), 0))
        gradient.setColorAt(0.55, QColor(overlay.red(), overlay.green(), overlay.blue(),
                                        int(60 + 40 * self.active_amount)))
        gradient.setColorAt(1.0, QColor(overlay.red(), overlay.green(), overlay.blue(), 210))
        painter.fillRect(rect, gradient)
        if self.active_amount < 0.999:
            dim = QColor(overlay)
            dim.setAlpha(int((1.0 - self.active_amount) * 90))
            painter.fillRect(rect, dim)

    def _paint_label(self, painter: QPainter, rect: QRectF) -> None:
        amount = self.active_amount
        offset = -14.0 * (1.0 - amount)
        main_px = max(14, min(22, int(self.height() * 0.045)))
        has_alt = bool(self.item.alt)
        alt_px = max(10, int(main_px * 0.68)) if has_alt else 0
        bar_height = main_px + alt_px + 10 if has_alt else 26

        painter.save()
        painter.setOpacity(amount)
        bar = QRectF(rect.left() + 20 + offset, rect.bottom() - 20 - bar_height, 3, bar_height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.accent_color)
        painter.drawRoundedRect(bar, 1.5, 1.5)

        text_left = bar.right() + 12 + offset
        text_width = max(0.0, rect.right() - 20 - text_left)

        main_font = QFont(self.font())
        main_font.setPixelSize(main_px)
        main_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(main_font)
        painter.setPen(self.text_color)
        main_label = painter.fontMetrics().elidedText(
            self.item.label, Qt.TextElideMode.ElideRight, int(text_width)
        )
        if has_alt:
            main_rect = QRectF(text_left, bar.top() - 1, text_width, main_px + 4)
            painter.drawText(
                main_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                main_label,
            )
            alt_font = QFont(self.font())
            alt_font.setPixelSize(alt_px)
            alt_font.setWeight(QFont.Weight.Medium)
            painter.setFont(alt_font)
            alt_color = QColor(self.text_color)
            alt_color.setAlpha(190)
            painter.setPen(alt_color)
            alt_label = painter.fontMetrics().elidedText(
                self.item.alt, Qt.TextElideMode.ElideRight, int(text_width)
            )
            alt_rect = QRectF(text_left, main_rect.bottom() + 1, text_width, alt_px + 4)
            painter.drawText(
                alt_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                alt_label,
            )
        else:
            main_rect = QRectF(text_left, bar.top(), text_width, bar_height)
            painter.drawText(
                main_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                main_label,
            )
        painter.restore()

    def _paint_spine(self, painter: QPainter, rect: QRectF) -> None:
        opacity = 1.0 - self.active_amount
        if opacity <= 0.02 or rect.width() < 16 or rect.width() > 110:
            return
        painter.save()
        painter.setOpacity(opacity * 0.85)

        painter.setPen(QPen(QColor(255, 255, 255, 32), 1))
        edge_x = rect.left() + 1.5
        painter.drawLine(
            QPointF(edge_x, rect.top() + self.radius),
            QPointF(edge_x, rect.bottom() - self.radius),
        )

        font = QFont(self.font())
        font.setPixelSize(max(11, min(14, int(rect.width() * 0.42))))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255, 190))
        metrics = painter.fontMetrics()
        characters = [character for character in self.item.label if not character.isspace()]
        if not characters:
            painter.restore()
            return
        line_height = metrics.height() + 2
        available = max(line_height, int(rect.height() - self.radius * 2 - 24))
        max_characters = max(1, available // line_height)
        if len(characters) > max_characters:
            characters = characters[:max_characters - 1] + ["…"]
        total_height = len(characters) * line_height
        top = rect.center().y() - total_height / 2
        for offset, character in enumerate(characters):
            character_rect = QRectF(rect.left(), top + offset * line_height,
                                    rect.width(), line_height)
            painter.drawText(character_rect, Qt.AlignmentFlag.AlignCenter, character)
        painter.restore()


class AccordionGallery(QWidget):
    """Qt 版手风琴画廊：可横向展开多个内容面板，支持悬停、点击与方向键切换。"""

    active_changed = Signal(int)
    item_activated = Signal(int)

    def __init__(self, items=None, default_index: int = 2, expand_ratio: float = 0.52,
                 gap: int = 8, radius: int = 14, duration: int = 500, parallax: float = 0.5,
                 tilt: float = 8, trigger: str = "hover", show_labels: bool = True,
                 parent=None):
        super().__init__(parent)
        self.items = list(items) if items is not None else list(default_gallery_items(12))
        if not self.items:
            self.items = [AccordionGalleryItem(label="画廊 01")]
        self.expand_ratio = max(0.2, min(0.9, expand_ratio))
        self.gap = max(0, gap)
        self.radius = max(0, radius)
        self.duration = max(0, duration)
        self.parallax = parallax
        self.tilt = tilt
        self.trigger = trigger
        self.show_labels = show_labels
        self.active_index = max(0, min(default_index, len(self.items) - 1))

        self._palette = PALETTES["copper"]
        self.panels: list[AccordionPanel] = []
        for index, item in enumerate(self.items):
            panel = AccordionPanel(index, item, self.radius, self.show_labels,
                                   self.parallax, self.tilt, self)
            panel.hovered.connect(self._on_hovered)
            panel.clicked.connect(self._on_clicked)
            panel.focused.connect(self._on_focused)
            panel.navigate.connect(self.step)
            panel.set_theme(self._palette)
            self.panels.append(panel)

        self._from_widths: list[float] = []
        self._to_widths: list[float] = []
        self._from_amounts: list[float] = []
        self._to_amounts: list[float] = []
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._on_animation_value)
        self._animation.finished.connect(self._on_animation_finished)

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(260)

    def set_theme(self, palette) -> None:
        self._palette = palette
        for panel in self.panels:
            panel.set_theme(palette)

    def sizeHint(self) -> QSize:
        return QSize(720, 460)

    def minimumSizeHint(self) -> QSize:
        return QSize(260, 260)

    def _target_widths(self, total_width: float) -> list[float]:
        count = len(self.panels)
        usable = max(1.0, total_width - self.gap * (count - 1))
        if count == 1:
            return [usable]
        collapsed = max(12.0, usable * (1.0 - self.expand_ratio) / (count - 1))
        active = max(usable * 0.25, usable - collapsed * (count - 1))
        return [active if index == self.active_index else collapsed for index in range(count)]

    def _apply_layout(self, widths: list[float], amounts: list[float]) -> None:
        x = 0.0
        height = self.height()
        count = len(self.panels)
        for index, panel in enumerate(self.panels):
            left = int(round(x))
            width = int(round(widths[index]))
            if index == count - 1:
                width = max(1, self.width() - left)
            panel.setGeometry(left, 0, max(1, width), height)
            panel.set_state(amounts[index], self.active_index)
            x += widths[index] + self.gap

    def _apply_final(self) -> None:
        if self.width() <= 0:
            return
        widths = self._target_widths(self.width())
        amounts = [1.0 if index == self.active_index else 0.0 for index in range(len(self.panels))]
        self._apply_layout(widths, amounts)

    def _on_hovered(self, index: int) -> None:
        if self.trigger == "hover":
            self.set_active(index)

    def _on_clicked(self, index: int) -> None:
        self.set_active(index, focus_panel=True)
        self.item_activated.emit(index)

    def _on_focused(self, index: int) -> None:
        self.set_active(index)

    def set_active(self, index: int, animate: bool = True, focus_panel: bool = False) -> None:
        count = len(self.panels)
        if count == 0:
            return
        index = max(0, min(count - 1, index))
        if index == self.active_index:
            if focus_panel:
                self.panels[index].setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.active_index = index
        target_widths = self._target_widths(self.width()) if self.width() > 0 else []
        target_amounts = [1.0 if i == index else 0.0 for i in range(count)]
        if not animate or self.width() <= 0 or self.duration == 0:
            self._animation.stop()
            if self.width() > 0:
                self._apply_layout(target_widths, target_amounts)
            self.active_changed.emit(index)
            if focus_panel:
                self.panels[index].setFocus(Qt.FocusReason.OtherFocusReason)
            return

        self._from_widths = [float(max(1, panel.width())) for panel in self.panels]
        self._from_amounts = [panel.active_amount for panel in self.panels]
        self._to_widths = target_widths
        self._to_amounts = target_amounts
        self._animation.stop()
        self._animation.setDuration(self.duration)
        self._animation.start()
        self.active_changed.emit(index)
        if focus_panel:
            self.panels[index].setFocus(Qt.FocusReason.OtherFocusReason)

    def step(self, delta: int) -> None:
        count = len(self.panels)
        if count == 0:
            return
        self.set_active((self.active_index + delta) % count, focus_panel=True)

    def refresh_layout(self) -> None:
        self._animation.stop()
        self._apply_final()

    def _on_animation_value(self, value) -> None:
        t = float(value)
        widths = [
            self._from_widths[i] + (self._to_widths[i] - self._from_widths[i]) * t
            for i in range(len(self.panels))
        ]
        amounts = [
            self._from_amounts[i] + (self._to_amounts[i] - self._from_amounts[i]) * t
            for i in range(len(self.panels))
        ]
        self._apply_layout(widths, amounts)

    def _on_animation_finished(self) -> None:
        self._apply_layout(self._to_widths, self._to_amounts)

    def resizeEvent(self, event):
        self._animation.stop()
        super().resizeEvent(event)
        self._apply_final()
