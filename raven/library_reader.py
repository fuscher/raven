"""Inline distance samples for the library reader, backed by the offline tables."""

from math import ceil

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QTextDocument
from PySide6.QtWidgets import QComboBox, QTextBrowser, QWidget

from .catalog_view import font
from .theme import active_palette


class DamageChart(QWidget):
    HEIGHT = 196
    SMALL_HEIGHT = 144

    def __init__(self, parent):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.ammo = QComboBox(self)
        self.ammo.setAccessibleName("伤害曲线弹种")
        self.ammo.setObjectName("curveAmmo")
        self.ammo.setGeometry(10, 7, 154, 28)
        self.ammo.currentIndexChanged.connect(self.change_ammo)
        self.distances = []
        self.sample = None
        self.english = False
        self.hide()

    def configure(self, distances, series, english):
        previous = self.ammo.currentIndex()
        self.english = english
        self.distances = distances
        self.ammo.clear()
        for label, values in series:
            self.ammo.addItem(label, values)
        if 0 <= previous < len(series):
            self.ammo.setCurrentIndex(previous)
        self.change_ammo()

    def change_ammo(self):
        self.sample = None
        self.update()

    def plot(self):
        return QRectF(42, 51, max(1, self.width() - 72), self.height() - 82)

    def sample_x(self, index):
        area = self.plot()
        return area.left() + area.width() * self.distances[index] / self.distances[-1]

    def mouseMoveEvent(self, event):
        if not self.distances:
            return
        point = event.position()
        self.sample = (min(range(len(self.distances)), key=lambda i: abs(self.sample_x(i) - point.x()))
                       if self.plot().adjusted(-10, -8, 10, 15).contains(point) else None)
        self.update()

    def leaveEvent(self, event):
        self.sample = None
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        values = self.ammo.currentData()
        if not values:
            return
        colors = active_palette()
        area = self.plot()
        ticks = 4 if self.height() >= self.HEIGHT else 2
        ceiling = max(ticks, ceil(max(values) / ticks) * ticks)
        points = [QPointF(self.sample_x(i), area.bottom() - value / ceiling * area.height())
                  for i, value in enumerate(values)]
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor(colors.panel))
            p.setFont(font(11))
            for tick in range(ticks + 1):
                y = area.bottom() - area.height() * tick / ticks
                p.setPen(QColor(colors.line))
                p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
                p.setPen(QColor(colors.muted))
                p.drawText(QRectF(0, y - 9, 34, 18), Qt.AlignRight | Qt.AlignVCenter,
                           str(ceiling * tick // ticks))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            path = QPainterPath(points[0])
            for point in points[1:]:
                path.lineTo(point)
            p.setPen(QPen(QColor(colors.accent), 2))
            p.drawPath(path)
            path.lineTo(area.bottomRight())
            path.lineTo(area.bottomLeft())
            fill = QColor(colors.accent)
            fill.setAlpha(24)
            p.fillPath(path, fill)
            for i, point in enumerate(points):
                x = point.x()
                if i == self.sample:
                    p.setPen(QPen(QColor(colors.accent), 1, Qt.DashLine))
                    p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
                p.setPen(QPen(QColor(colors.accent), 2))
                p.setBrush(QColor(colors.accent if i == self.sample else colors.panel))
                radius = 5 if i == self.sample else 3
                p.drawEllipse(point, radius, radius)
                p.setPen(QColor(colors.muted))
                p.drawText(QRectF(x - 22, area.bottom() + 5, 44, 20), Qt.AlignCenter,
                           f"{self.distances[i]} m")
            if self.sample is not None:
                label = "Damage" if self.english else "伤害"
                text = f"{self.distances[self.sample]} m  ·  {label} {values[self.sample]}"
                p.setFont(font(12, True))
                p.setPen(QColor(colors.accent))
                p.drawText(QRectF(166, 7, self.width() - 178, 28),
                           Qt.AlignVCenter | Qt.AlignRight, text)


class LibraryReader(QTextBrowser):
    """Reserve a line in the document so the live plot scrolls with its table."""

    @property
    def chart_placeholder(self):
        return f'<p style="margin:4px 0"><img src="raven:curve" width="1" height="{self.chart_height}"></p>'


    def __init__(self):
        super().__init__()
        self.chart_height = DamageChart.HEIGHT
        self.chart = DamageChart(self.viewport())
        self.chart_cursor = None
        self.verticalScrollBar().valueChanged.connect(self.position_chart)
        self.document().documentLayout().documentSizeChanged.connect(self.position_chart)

    def set_article(self, html, distances, series, english, changed_card):
        if not changed_card and self.property("content") == html:
            return
        at_chart = not changed_card and self.chart.isVisible()
        self.chart_cursor = None
        self.chart.hide()
        self.setProperty("content", html)
        self.setHtml(html)
        if distances and series:
            spacer = QImage(1, 1, QImage.Format_ARGB32)
            spacer.fill(Qt.transparent)
            self.document().addResource(QTextDocument.ImageResource, QUrl("raven:curve"), spacer)
            if changed_card:
                self.chart.ammo.setCurrentIndex(-1)
            self.chart.configure(distances, series, english)
            cursor = self.document().find("\ufffc")
            if not cursor.isNull():
                cursor.clearSelection()
                self.chart_cursor = cursor
                self.position_chart()
        if at_chart and self.chart_cursor:
            self.scrollToAnchor("falloff")
        else:
            self.verticalScrollBar().setValue(0)

    def position_chart(self):
        if self.chart_cursor is None:
            return
        y = self.cursorRect(self.chart_cursor).top()
        viewport = self.viewport()
        self.chart.setGeometry(4, y, max(1, viewport.width() - 10), self.chart_height)
        self.chart.setVisible(-self.chart_height < y < viewport.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.position_chart()
