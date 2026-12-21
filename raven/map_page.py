from collections import Counter
from math import cos, radians, sin
from urllib.parse import quote

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QModelIndex, QPoint, QPointF, QRect, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QCompleter,
    QFrame,
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QToolButton,
    QRubberBand,
    QScrollArea,
    QSlider,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .dialogs import MessageDialog, RavenDialog, get_text
from .library import (
    DEFAULT_MAP_ID,
    DEFAULT_MARKER_COLOR,
    DEFAULT_MARKER_SHAPE,
    MARKER_COLORS,
    MARKER_SCALE_MAX,
    MARKER_SCALE_MIN,
    MARKER_SHAPES,
    MapMarker,
    MarkerCategory,
    Preferences,
    custom_layer_key,
    search_key,
)
from .map_overlay import MapOverlay, default_overlay_geometry
from .map_places import COMPOUND_TRANSLATIONS, STILLWATER
from .quick_marks import QuickMark, QuickMarks
from .theme import PALETTES, glyph
from .titlebar import SegmentedTabBar
from .wiki_map import (
    GROUP_STYLES,
    LOCAL_GROUPS,
    MAP_DEFINITIONS,
    REFERENCE_LAYERS,
    WIKI_BOUNDS,
    WikiMapCache,
    group_style,
    reference_map_url,
)

MAPS = {
    DEFAULT_MAP_ID: ("静水河口", STILLWATER),
    **{key: (entry.name, ()) for key, entry in MAP_DEFINITIONS.items() if key != DEFAULT_MAP_ID},
}
MAP_BOUNDS = QRectF(0, 0, 960, 600)
PLACE_COLOR = QColor("#e4dfc7")
MARKER_BASE_SIZE = 12.0
SHAPE_LABELS = {
    "diamond": "菱形",
    "star": "星型",
    "fan": "扇形",
    "hexagon": "正六边形",
    "pentagon": "正五边形",
}
WIKI_BASE = "https://huntshowdown.wiki.gg/wiki/"
GROUP_ORDER = list(GROUP_STYLES)
GROUP_SIZES = {
    "Compounds": 15,
    "Boss_Lairs": 11,
    "Rotjaw_Spawns": 10,
    "Hellborn_Spawns": 10,
    "Extraction_Points": 10,
    "Spawn_Points": 6,
    "Watch_Tower": 7,
    "Hunting_Tower": 7,
    "Towers": 8,
    "Arsenals": 8,
    "Beetle_Spawns": 8,
    "Brute_Spawns": 8,
    "Easter_Eggs": 7,
    "Cash_Registers": 8,
    "Workbenches": 9,
    "Supply_Points": 10,
    "Christmas_Crates": 10,
}


def shape_path(shape: str, size: float) -> QPainterPath:
    half = size / 2
    path = QPainterPath()
    if shape == "diamond":
        path.moveTo(0, -half)
        path.lineTo(half, 0)
        path.lineTo(0, half)
        path.lineTo(-half, 0)
        path.closeSubpath()
    elif shape == "triangle":
        path.moveTo(0, -half)
        path.lineTo(half, half)
        path.lineTo(-half, half)
        path.closeSubpath()
    elif shape == "square":
        path.addRect(-half, -half, size, size)
    elif shape == "star":
        for index in range(10):
            radius = half if index % 2 == 0 else half * 0.42
            angle = radians(-90 + index * 36)
            point = QPointF(radius * cos(angle), radius * sin(angle))
            if index == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        path.closeSubpath()
    elif shape == "fan":
        # An inverted triangle whose top edge is replaced by an arc.
        path.moveTo(0, half)
        path.lineTo(-half, -half * 0.732)
        path.arcTo(QRectF(-size, half - size, size * 2, size * 2), 120, -60)
        path.closeSubpath()
    elif shape in ("hexagon", "pentagon"):
        sides = 6 if shape == "hexagon" else 5
        for index in range(sides):
            angle = radians(-90 + index * 360 / sides)
            point = QPointF(half * cos(angle), half * sin(angle))
            if index == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        path.closeSubpath()
    else:
        path.addEllipse(QPointF(0, 0), half, half)
    return path


def shape_pixmap(color: str, shape: str, size: float, canvas: int = 24) -> QPixmap:
    pixmap = QPixmap(canvas, canvas)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(canvas / 2, canvas / 2)
    painter.setPen(QPen(QColor(14, 19, 16, 190), 1.2))
    painter.setBrush(QColor(color))
    painter.drawPath(shape_path(shape, size))
    painter.end()
    return pixmap


def category_icon(category: MarkerCategory, canvas: int = 24) -> QIcon:
    size = min(MARKER_BASE_SIZE * category.scale * 0.8, canvas - 4)
    return QIcon(shape_pixmap(category.color, category.shape, size, canvas))


def shape_icon(color: str, shape: str) -> QIcon:
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(9, 9)
    painter.setPen(QPen(QColor("#1c2420"), 1))
    painter.setBrush(QColor(color))
    if shape == "pin":
        painter.drawEllipse(QPointF(0, -1), 4, 4)
        painter.drawPolygon(QPolygonF([QPointF(0, 7.5), QPointF(-3.4, 1), QPointF(3.4, 1)]))
    else:
        painter.drawPath(shape_path(shape, 9))
    painter.end()
    return QIcon(pixmap)


class MarkerItem(QGraphicsItem):
    """A map marker drawn by RAVEN; it keeps its screen size while zooming."""

    def __init__(self, color: str, shape: str, size: float, label: str = "", z: float = 2):
        super().__init__()
        self.color = QColor(color)
        self.shape_name = shape
        self.size = float(size)
        self.label = label
        self.selected = False
        self.base_z = z
        self.font = QFont()
        self.font.setPixelSize(11)
        self.font.setBold(True)
        self.label_lines = label.splitlines()
        metrics = QFontMetrics(self.font)
        self.text_width = max((metrics.horizontalAdvance(line) for line in self.label_lines), default=0)
        self.label_offset = (len(self.label_lines) - 1) * 7 if label else 0
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(z)
        half = self.size / 2
        bounds = QRectF(-half - 5, -half - 5, self.size + 10, self.size + 10)
        if label:
            bounds = bounds.united(QRectF(half + 5, -10 - self.label_offset,
                                         self.text_width + 6, 20 + 2 * self.label_offset))
        self._bounds = bounds

    def boundingRect(self) -> QRectF:
        return self._bounds

    def set_selected(self, selected: bool) -> None:
        if selected != self.selected:
            self.selected = selected
            self.setZValue(self.base_z + 10 if selected else self.base_z)
            self.update()

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        half = self.size / 2
        pen = QPen(QColor("#ffffff") if self.selected else QColor(14, 19, 16, 190),
                   2.2 if self.selected else 1.2)
        painter.setPen(pen)
        painter.setBrush(self.color)
        if self.shape_name == "pin":
            painter.drawEllipse(QPointF(0, -half * 0.18), half, half)
            painter.drawPolygon(QPolygonF([
                QPointF(0, half * 0.98),
                QPointF(-half * 0.6, half * 0.2),
                QPointF(half * 0.6, half * 0.2),
            ]))
        else:
            painter.drawPath(shape_path(self.shape_name, self.size))
        if self.label:
            path = QPainterPath()
            for i, line in enumerate(self.label_lines):
                path.addText(half + 7, 4 - self.label_offset + 14 * i, self.font, line)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(10, 14, 12, 210), 3))
            painter.drawPath(path)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#f4efe3"))
            painter.drawPath(path)


class MapView(QGraphicsView):
    point_requested = Signal(QPointF)
    placement_cancelled = Signal()
    marker_requested = Signal(tuple)
    marker_toggled = Signal(tuple)
    area_selected = Signal(QRectF)
    background_clicked = Signal()
    delete_requested = Signal()
    escape_pressed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("mapView")
        self.setAccessibleName("互动地图")
        self.bounds = MAP_BOUNDS
        self.setScene(QGraphicsScene(MAP_BOUNDS, self))
        self.colors = PALETTES["copper"]
        self.map_background: QPixmap | None = None
        self.placeholder: tuple[str, str] | None = None
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.in_overview = True
        self.placing = False
        self.placement_start: QPoint | None = None
        self.marker_start: QPoint | None = None
        self.pan_start: QPoint | None = None
        self.pan_scroll = (0, 0)
        self.rubber_origin: QPoint | None = None
        self.rubber = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
        self._update_cursor()

    def set_map_background(self, pixmap: QPixmap | None) -> None:
        self.map_background = pixmap
        self.viewport().update()

    def set_placeholder(self, title: str = "", hint: str = "") -> None:
        self.placeholder = (title, hint) if title else None
        self.viewport().update()

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.fillRect(rect, QColor(self.colors.field))
        pixmap = self.map_background
        if pixmap is not None and not pixmap.isNull():
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(self.bounds, pixmap, QRectF(pixmap.rect()))
            painter.restore()
            return
        painter.save()
        dot = QColor(self.colors.muted)
        dot.setAlpha(44)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot)
        step = 26
        left = int(rect.left() // step) * step
        top = int(rect.top() // step) * step
        x = left
        while x <= rect.right() + step:
            y = top
            while y <= rect.bottom() + step:
                painter.drawEllipse(QPointF(x, y), 1.1, 1.1)
                y += step
            x += step
        painter.restore()
        if self.placeholder:
            self._draw_placeholder(painter)

    def _draw_placeholder(self, painter: QPainter) -> None:
        title, hint = self.placeholder
        center = self.mapToScene(self.viewport().rect().center())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        title_font = QFont(painter.font())
        title_font.setPixelSize(21)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        metrics = QFontMetrics(title_font)
        painter.setPen(QColor(self.colors.text))
        painter.drawText(
            QRectF(center.x() - 300, center.y() - 34, 600, 30),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            metrics.elidedText(title, Qt.TextElideMode.ElideRight, 560),
        )
        hint_font = QFont(painter.font())
        hint_font.setPixelSize(13)
        hint_font.setWeight(QFont.Weight.Normal)
        painter.setFont(hint_font)
        painter.setPen(QColor(self.colors.muted))
        painter.drawText(
            QRectF(center.x() - 300, center.y() + 1, 600, 24),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            hint,
        )
        painter.restore()

    def set_bounds(self, bounds: QRectF) -> None:
        self.bounds = QRectF(bounds)
        self.scene().setSceneRect(self.bounds)

    def overview(self) -> None:
        self.in_overview = True
        self.resetTransform()
        self.fitInView(self.bounds, Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.in_overview:
            self.overview()

    def zoom(self, factor: float, anchor: QPoint | None = None) -> None:
        minimum = min(
            (self.viewport().width() - 4) / self.bounds.width(),
            (self.viewport().height() - 4) / self.bounds.height(),
        )
        current = self.transform().m11()
        maximum = max(1.25, minimum * 6)
        target = min(maximum, max(minimum, current * factor))
        if target <= 0 or target == current:
            return
        point = self.mapToScene(anchor) if anchor is not None else None
        self.in_overview = False
        self.scale(target / current, target / current)
        if point is not None:
            offset = self.mapFromScene(point) - anchor
            horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
            horizontal.setValue(horizontal.value() + offset.x())
            vertical.setValue(vertical.value() + offset.y())

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        if steps:
            self.zoom(1.2 ** steps, event.position().toPoint())
        event.accept()

    def locate(self, point: QPointF) -> None:
        self.zoom(max(1.0, 0.95 / self.transform().m11()))
        self.centerOn(point)

    def _update_cursor(self) -> None:
        if self.pan_start is not None:
            cursor = Qt.CursorShape.ClosedHandCursor
        elif self.placing:
            cursor = Qt.CursorShape.CrossCursor
        else:
            cursor = Qt.CursorShape.OpenHandCursor
        self.viewport().setCursor(cursor)

    def cancel_rubber(self) -> None:
        self.rubber.hide()
        self.rubber_origin = None

    def set_placement(self, enabled: bool) -> None:
        self.placing = enabled
        self.placement_start = None
        self.cancel_rubber()
        self._update_cursor()
        if enabled:
            self.setFocus()

    def mousePressEvent(self, event):
        self.setFocus()
        button = event.button()
        if button in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self.pan_start = event.position().toPoint()
            horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
            self.pan_scroll = (horizontal.value(), vertical.value())
            self._update_cursor()
            event.accept()
            return
        if button == Qt.MouseButton.LeftButton:
            self.marker_start = event.position().toPoint()
            if self.placing:
                self.placement_start = self.marker_start
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.pan_start is not None:
            delta = event.position().toPoint() - self.pan_start
            horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
            horizontal.setValue(self.pan_scroll[0] - delta.x())
            vertical.setValue(self.pan_scroll[1] - delta.y())
            event.accept()
            return
        if (not self.placing and self.marker_start is not None
                and event.buttons() & Qt.MouseButton.LeftButton):
            position = event.position().toPoint()
            if self.rubber_origin is None:
                if (position - self.marker_start).manhattanLength() < QApplication.startDragDistance():
                    return
                self.rubber_origin = self.marker_start
            self.rubber.setGeometry(QRect(self.rubber_origin, position).normalized())
            self.rubber.show()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        button = event.button()
        if button in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            if self.pan_start is not None:
                self.pan_start = None
                self._update_cursor()
                event.accept()
                return
            super().mouseReleaseEvent(event)
            return
        if button == Qt.MouseButton.LeftButton:
            start, self.marker_start = self.marker_start, None
            position = event.position().toPoint()
            if self.placing:
                placing_start, self.placement_start = self.placement_start, None
                self.cancel_rubber()
                if (placing_start is not None
                        and (position - placing_start).manhattanLength() < QApplication.startDragDistance()):
                    point = self.mapToScene(position)
                    if self.bounds.contains(point):
                        self.point_requested.emit(point)
                event.accept()
                return
            if self.rubber_origin is not None:
                origin, self.rubber_origin = self.rubber_origin, None
                self.rubber.hide()
                rect = QRectF(self.mapToScene(origin), self.mapToScene(position)).normalized()
                event.accept()
                self.area_selected.emit(rect)
                return
            event.accept()
            if start is None or (position - start).manhattanLength() >= QApplication.startDragDistance():
                return
            additive = bool(event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                                 | Qt.KeyboardModifier.ShiftModifier))
            item = self.itemAt(position)
            while item is not None:
                key = item.data(0)
                if key is not None:
                    key = tuple(key)
                    if additive:
                        self.marker_toggled.emit(key)
                    else:
                        self.marker_requested.emit(key)
                    return
                item = item.parentItem()
            if not additive:
                self.background_clicked.emit()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            if self.placing:
                self.placement_cancelled.emit()
            else:
                self.escape_pressed.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Delete:
            self.delete_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class CategoryDialog(RavenDialog):
    """Editor for a custom annotation category: name, shape, colour and size."""

    def __init__(self, parent: QWidget | None, title: str,
                 category: MarkerCategory | None = None,
                 suggested_name: str = "", default_color: str = DEFAULT_MARKER_COLOR):
        super().__init__(parent, title)
        self.setModal(True)
        self.setMinimumWidth(320)
        self.shape = category.shape if category is not None else DEFAULT_MARKER_SHAPE
        self.color = category.color if category is not None else default_color
        self.scale = category.scale if category is not None else 1.0

        layout = self.body
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel("名称"))
        self.name = QLineEdit()
        self.name.setMaxLength(48)
        self.name.setAccessibleName("图注名称")
        self.name.setPlaceholderText(f"留空则为「{suggested_name}」" if suggested_name else "图注名称")
        if category is not None:
            self.name.setText(category.name)
        layout.addWidget(self.name)

        layout.addWidget(QLabel("图标形状"))
        shape_row = QHBoxLayout()
        shape_row.setSpacing(6)
        self.shape_group = QButtonGroup(self)
        self.shape_group.setExclusive(True)
        self.shape_buttons: dict[str, QPushButton] = {}
        for shape in MARKER_SHAPES:
            button = QPushButton()
            button.setObjectName("quietButton")
            button.setCheckable(True)
            button.setFixedSize(34, 34)
            button.setIconSize(QSize(22, 22))
            button.setToolTip(SHAPE_LABELS[shape])
            button.setAccessibleName(SHAPE_LABELS[shape])
            button.setChecked(shape == self.shape)
            button.clicked.connect(lambda _checked=False, value=shape: self.set_shape(value))
            self.shape_group.addButton(button)
            self.shape_buttons[shape] = button
            shape_row.addWidget(button)
        shape_row.addStretch()
        layout.addLayout(shape_row)

        layout.addWidget(QLabel("颜色"))
        self.color_group = QButtonGroup(self)
        self.color_group.setExclusive(True)
        self.color_buttons: dict[str, QPushButton] = {}
        for start in range(0, len(MARKER_COLORS), 6):
            color_row = QHBoxLayout()
            color_row.setSpacing(4)
            for color in MARKER_COLORS[start:start + 6]:
                button = QPushButton()
                button.setCheckable(True)
                button.setFixedSize(22, 22)
                button.setToolTip(color)
                button.setAccessibleName(f"颜色 {color}")
                button.setChecked(color == self.color)
                button.setStyleSheet(
                    f"QPushButton {{ background: {color}; border: 2px solid transparent;"
                    f" border-radius: 11px; }}"
                    f"QPushButton:checked {{ border-color: #f4efe3; }}"
                )
                button.clicked.connect(lambda _checked=False, value=color: self.set_color(value))
                self.color_group.addButton(button)
                self.color_buttons[color] = button
                color_row.addWidget(button)
            color_row.addStretch()
            layout.addLayout(color_row)

        size_head = QHBoxLayout()
        size_head.addWidget(QLabel("大小"))
        size_head.addStretch()
        self.scale_label = QLabel()
        size_head.addWidget(self.scale_label)
        layout.addLayout(size_head)
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setAccessibleName("图注大小")
        self.size_slider.setRange(round(MARKER_SCALE_MIN * 100), round(MARKER_SCALE_MAX * 100))
        self.size_slider.setSingleStep(10)
        self.size_slider.setPageStep(10)
        self.size_slider.setValue(round(self.scale * 100))
        self.size_slider.valueChanged.connect(self.set_scale)
        layout.addWidget(self.size_slider)

        preview_row = QHBoxLayout()
        preview_row.addWidget(QLabel("预览"))
        preview_row.addStretch()
        self.preview = QLabel()
        self.preview.setFixedSize(56, 56)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_row.addWidget(self.preview)
        layout.addLayout(preview_row)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        confirm = QPushButton("确定")
        confirm.setObjectName("primary")
        confirm.setDefault(True)
        confirm.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        layout.addLayout(buttons)
        self.refresh_preview()

    def refresh_preview(self) -> None:
        self.scale_label.setText(f"{self.scale:.1f}×")
        for shape, button in self.shape_buttons.items():
            button.setIcon(QIcon(shape_pixmap(self.color, shape, 12, 22)))
        self.preview.setPixmap(shape_pixmap(self.color, self.shape,
                                            MARKER_BASE_SIZE * self.scale, 56))

    def set_shape(self, shape: str) -> None:
        if shape in MARKER_SHAPES:
            self.shape = shape
            self.shape_buttons[shape].setChecked(True)
            self.refresh_preview()

    def set_color(self, color: str) -> None:
        if color in MARKER_COLORS:
            self.color = color
            self.color_buttons[color].setChecked(True)
            self.refresh_preview()

    def set_scale(self, value: int) -> None:
        self.scale = min(MARKER_SCALE_MAX, max(MARKER_SCALE_MIN, round(value / 100, 2)))
        self.refresh_preview()

    def values(self) -> tuple[str, str, str, float]:
        return self.name.text().strip(), self.shape, self.color, self.scale


class MapPage(QWidget):
    def __init__(self, preferences: Preferences, compact: bool, maps: WikiMapCache | None = None):
        super().__init__()
        self.preferences = preferences
        self.compact = compact
        self.map_caches = maps
        self.maps: WikiMapCache | None = None
        self.view = MapView()
        self.view.colors = PALETTES[preferences.options["theme"]]
        self.markers = {}
        self.meta = {}
        self.selected_key: tuple[str, str] | None = None
        self.selected_keys: set[tuple] = set()
        self.active_category_id: str | None = None
        self.category_rows: dict[str, QTreeWidgetItem] = {}
        self.places = {}
        self.map_id = ""
        self.wiki = False
        self.compounds = {
            search_key(place.english_name): place
            for place in STILLWATER
            if place.english_name
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.map_tabs: SegmentedTabBar | None = None
        self.selector: QComboBox | None = None
        if compact:
            self.selector = QComboBox()
            self.selector.setAccessibleName("选择地图")
            self.selector.setMinimumWidth(164)
            self.selector.setToolTip("切换当前查看的地图。")
            for map_id, (name, _) in MAPS.items():
                self.selector.addItem(name, map_id)
            toolbar.addWidget(self.selector)
        else:
            self.map_tabs = SegmentedTabBar(PALETTES[self.preferences.options["theme"]], self)
            self.map_tabs.setObjectName("mapTabs")
            self.map_tabs.setAccessibleName("选择地图")
            self.map_tabs.setToolTip("切换当前查看的地图。")
            self.map_tabs.setDrawBase(False)
            self.map_tabs.setExpanding(False)
            self.map_tabs.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.map_tabs.setUsesScrollButtons(True)
            self.map_tabs.setElideMode(Qt.TextElideMode.ElideRight)
            for map_id, (name, _) in MAPS.items():
                index = self.map_tabs.addTab(name)
                self.map_tabs.setTabData(index, map_id)
            self.map_tabs.setCurrentIndex(0)
            toolbar.addWidget(self.map_tabs, 0, Qt.AlignmentFlag.AlignVCenter)
        toolbar.addStretch()
        self.cache_button: QPushButton | None = None
        self.overlay_button: QPushButton | None = None
        self.overlay: MapOverlay | None = None
        self.quick_marks = QuickMarks()
        self.overlay_shortcut = ""
        self.overlay_from_hotkey = False
        self.auto_switching = False
        self.overlay_calibrations = {}
        self.auto_controller = None
        if not compact and maps is not None:
            self.cache_button = QPushButton("缓存地图")
            self.cache_button.setObjectName("mapAction")
            self.cache_button.setFixedHeight(32)
            self.cache_button.clicked.connect(self.request_cache)
            toolbar.addWidget(self.cache_button)
            self.overlay_button = QPushButton("悬浮图层…")
            self.overlay_button.setObjectName("mapAction")
            self.overlay_button.setFixedHeight(32)
            self.overlay_button.clicked.connect(self.open_map_overlay)
            toolbar.addWidget(self.overlay_button)
        viewport_controls = QHBoxLayout()
        viewport_controls.setSpacing(4)
        for label, description, factor in (("−", "缩小地图", 1 / 1.2), ("+", "放大地图", 1.2)):
            button = QPushButton(label)
            button.setObjectName("quietButton")
            button.setAccessibleName(description)
            button.setToolTip(description)
            button.setFixedSize(30, 30)
            button.clicked.connect(lambda _checked, scale=factor: self.view.zoom(scale))
            viewport_controls.addWidget(button)
        overview = QPushButton("全图")
        overview.setObjectName("quietButton")
        overview.setToolTip("恢复为完整地图视图。")
        overview.clicked.connect(self.view.overview)
        viewport_controls.addWidget(overview)
        if compact:
            toolbar.addLayout(viewport_controls)
        layout.addLayout(toolbar)

        self.hint = QLabel()
        self.hint.setObjectName("subtitle")
        self.hint.setWordWrap(True)

        self.legend: QTreeWidget | None = None
        self.legend_rows: dict[str, QTreeWidgetItem] = {}
        self.legend_title: QLabel | None = None
        self.cache_message = ""

        if compact:
            self.results = QListWidget()
            self.results.setAccessibleName("个人标记")
            self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.results.currentItemChanged.connect(self.select_pin_result)
            self.results.itemActivated.connect(self.select_pin_result)
            layout.addWidget(self.view, 1)
            layout.addWidget(self.hint)
            layout.addWidget(self.results)
        else:
            body = QHBoxLayout()
            body.setSpacing(10)
            body.addWidget(self.view, 3)
            panel = QWidget()
            panel.setObjectName("mapTools")
            panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            sidebar = QVBoxLayout(panel)
            sidebar.setContentsMargins(14, 14, 14, 16)
            sidebar.setSpacing(10)
            title = QLabel("地图工具")
            title.setObjectName("indexTitle")
            heading = QHBoxLayout()
            heading.addWidget(title)
            heading.addStretch()
            heading.addLayout(viewport_controls)
            sidebar.addLayout(heading)
            self.search = QLineEdit()
            self.search.setPlaceholderText("搜索地点或标记")
            self.search.setAccessibleName("搜索地点或标记")
            self.search.setClearButtonEnabled(True)
            self.suggestions = QStandardItemModel(self)
            self.completer = QCompleter(self.suggestions, self)
            # The model already filters by both names and map metadata.
            self.completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
            self.completer.setMaxVisibleItems(6)
            self.completer.setWidget(self.search)
            popup = QListView()
            popup.setObjectName("mapSuggestions")
            popup.setAccessibleName("地图搜索建议")
            popup.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            popup.setUniformItemSizes(True)
            popup.verticalScrollBar().setObjectName("mapSuggestionScroll")
            self.completer.setPopup(popup)
            self.completer.activated[QModelIndex].connect(self.activate_suggestion)
            self.search.textChanged.connect(self.search_changed)
            sidebar.addWidget(self.search)
            self.legend_title = QLabel("图层")
            self.legend_title.setObjectName("sectionLabel")
            sidebar.addWidget(self.legend_title)
            self.legend = QTreeWidget()
            self.legend.setObjectName("mapLegend")
            self.legend.setAccessibleName("地图图层")
            self.legend.setColumnCount(2)
            self.legend.setHeaderHidden(True)
            header = self.legend.header()
            header.setStretchLastSection(False)
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
            self.legend.setColumnWidth(1, 36)
            self.legend.setRootIsDecorated(False)
            self.legend.setIndentation(20)
            self.legend.setUniformRowHeights(True)
            self.legend.setExpandsOnDoubleClick(False)
            self.legend.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.legend.setMinimumHeight(96)
            self.legend.itemChanged.connect(self.toggle_legend)
            sidebar.addWidget(self.legend, 1)
            opacity_row = QHBoxLayout()
            opacity_row.setSpacing(8)
            opacity_label = QLabel("图注透明度")
            opacity_label.setObjectName("sectionLabel")
            opacity_row.addWidget(opacity_label)
            self.opacity = QSlider(Qt.Orientation.Horizontal)
            self.opacity.setAccessibleName("图注透明度")
            self.opacity.setToolTip("调整当前地图所有图注的透明度。")
            self.opacity.setRange(10, 100)
            self.opacity.setSingleStep(5)
            self.opacity.setPageStep(10)
            self.opacity.setValue(round(self.preferences.options["marker_opacity"] * 100))
            self.opacity.valueChanged.connect(self.opacity_changed)
            self.opacity.sliderReleased.connect(self.opacity_committed)
            opacity_row.addWidget(self.opacity, 1)
            self.opacity_value = QLabel(f"{self.opacity.value()}%")
            self.opacity_value.setObjectName("subtitle")
            self.opacity_value.setMinimumWidth(38)
            self.opacity_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            opacity_row.addWidget(self.opacity_value)
            sidebar.addLayout(opacity_row)
            self.build_marker_box()
            sidebar.addWidget(self.marker_box)
            self.place_details = QLabel()
            self.place_details.setTextFormat(Qt.TextFormat.PlainText)
            self.place_details.setWordWrap(True)
            self.place_details.setObjectName("subtitle")
            sidebar.addWidget(self.place_details)
            self.wiki_link = QLabel()
            self.wiki_link.setOpenExternalLinks(True)
            self.wiki_link.setTextFormat(Qt.TextFormat.RichText)
            self.wiki_link.setWordWrap(True)
            sidebar.addWidget(self.wiki_link)
            self.source_rule: QFrame | None = None
            self.source_title: QLabel | None = None
            if self.cache_button is not None:
                self.source_rule = QFrame()
                self.source_rule.setObjectName("rule")
                self.source_rule.setFixedHeight(1)
                sidebar.addSpacing(4)
                sidebar.addWidget(self.source_rule)
                sidebar.addSpacing(2)
                self.source_title = QLabel("地图来源")
                self.source_title.setObjectName("sectionLabel")
                sidebar.addWidget(self.source_title)
                self.cache_status = QLabel()
                self.cache_status.setObjectName("subtitle")
                self.cache_status.setTextFormat(Qt.TextFormat.RichText)
                self.cache_status.setTextInteractionFlags(
                    Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
                )
                self.cache_status.linkActivated.connect(self.toggle_cache_details)
                sidebar.addWidget(self.cache_status)
                self.cache_details = QLabel()
                self.cache_details.setObjectName("subtitle")
                self.cache_details.setTextFormat(Qt.TextFormat.PlainText)
                self.cache_details.setWordWrap(True)
                self.cache_details.hide()
                sidebar.addWidget(self.cache_details)
                self.cache_feedback = QLabel()
                self.cache_feedback.setObjectName("status")
                self.cache_feedback.setTextFormat(Qt.TextFormat.PlainText)
                self.cache_feedback.setWordWrap(True)
                sidebar.addWidget(self.cache_feedback)
            # Without the legend there is nothing above the marks that should
            # absorb leftover height, so park it at the bottom of the panel.
            sidebar.addStretch(0)
            self.sidebar_layout = sidebar
            self.sidebar_stretch_index = sidebar.count() - 1
            scroller = QScrollArea()
            scroller.setWidgetResizable(True)
            scroller.setFrameShape(QFrame.Shape.NoFrame)
            scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroller.setWidget(panel)
            scroller.setMinimumWidth(258)
            body.addWidget(scroller, 1)
            layout.addLayout(body, 1)
            layout.addWidget(self.hint)
            self.view.point_requested.connect(self.add_marker_at)
            self.view.placement_cancelled.connect(lambda: self.add.setChecked(False))

        self.preferences.markers_changed.connect(self.refresh_markers)
        self.preferences.option_changed.connect(self.apply_map_option)
        self.view.marker_requested.connect(self.activate_marker)
        self.view.marker_toggled.connect(self.toggle_marker)
        self.view.area_selected.connect(self.select_area)
        self.view.background_clicked.connect(self.clear_marker_selection)
        self.view.delete_requested.connect(self.remove_selected_markers)
        self.view.escape_pressed.connect(self.clear_marker_selection)
        if self.map_tabs is not None:
            self.map_tabs.currentChanged.connect(self.switch_map)
        if self.selector is not None:
            self.selector.currentIndexChanged.connect(self.switch_map)
        if self.map_tabs is not None and self.map_caches is not None:
            for map_id in MAPS:
                self.map_caches.for_map(map_id).changed.connect(self._refresh_map_tabs)
        self.apply_map_option("map_id")
        self.update_cache_ui()

    def switch_map(self, _index: int = 0) -> None:
        map_id = self.current_map_id()
        if not map_id or not self.preferences.set_option("map_id", map_id):
            self.apply_map_option("map_id")

    def map_ids(self) -> tuple[str, ...]:
        return tuple(MAPS)

    def current_map_id(self) -> str:
        if self.map_tabs is not None:
            index = self.map_tabs.currentIndex()
            if index >= 0:
                return str(self.map_tabs.tabData(index))
        elif self.selector is not None:
            data = self.selector.currentData()
            if data:
                return str(data)
        return self.map_id or DEFAULT_MAP_ID

    def select_map(self, map_id: str) -> bool:
        if self.map_tabs is not None:
            for index in range(self.map_tabs.count()):
                if self.map_tabs.tabData(index) == map_id:
                    self.map_tabs.setCurrentIndex(index)
                    return True
            return False
        if self.selector is not None:
            index = self.selector.findData(map_id)
            if index < 0:
                return False
            self.selector.setCurrentIndex(index)
            return True
        return False

    def map_cached(self, map_id: str) -> bool:
        if self.map_caches is None or map_id not in MAP_DEFINITIONS:
            return False
        return self.map_caches.for_map(map_id).loaded

    def _refresh_map_tabs(self) -> None:
        if self.map_tabs is None:
            return
        for index in range(self.map_tabs.count()):
            map_id = self.map_tabs.tabData(index)
            if map_id not in MAPS:
                continue
            status = "已缓存 Wiki 地图" if self.map_cached(map_id) else "未缓存 Wiki 地图"
            self.map_tabs.setTabToolTip(index, f"{MAPS[map_id][0]} · {status}")

    def apply_map_option(self, key: str) -> None:
        if key == "theme":
            palette = PALETTES[self.preferences.options[key]]
            self.view.colors = palette
            self.view.viewport().update()
            if self.map_tabs is not None:
                self.map_tabs.set_colors(palette)
                self.map_tabs.sync_indicator()
            if not self.compact:
                self.sync_marker_icons()
            self.update_cache_ui()
            self.rebuild_legend()
            self.refresh_results()
            return
        if key == "map_label_language":
            self.rebuild(preserve_view=True)
            return
        if key == "map_layers":
            self.apply_layers()
            return
        if key == "marker_opacity":
            self.sync_opacity_slider()
            self.apply_marker_opacity(self.preferences.options["marker_opacity"])
            return
        if key != "map_id":
            return
        self._apply_map(self.preferences.options[key])

    def _apply_map(self, map_id):
        if map_id not in MAPS:
            map_id = DEFAULT_MAP_ID
        if self.map_tabs is not None:
            if self.current_map_id() != map_id:
                with QSignalBlocker(self.map_tabs):
                    self.select_map(map_id)
                self.map_tabs.sync_indicator()
        elif self.selector is not None:
            with QSignalBlocker(self.selector):
                self.selector.setCurrentIndex(self.selector.findData(map_id))
        if self.map_id == map_id:
            return
        if self.overlay is not None:
            # Changing maps invalidates the scene even when preserving calibration.
            self.overlay.clear_layer(preserve_alignment=self.auto_switching)
        if self.maps is not None:
            self.maps.changed.disconnect(self.cache_changed)
            self.maps.failed.disconnect(self.cache_failed)
            self.maps.progress.disconnect(self.cache_progress)
        self.maps = self.map_caches.for_map(map_id) if self.map_caches is not None and map_id in MAP_DEFINITIONS else None
        self.cache_message = ""
        if self.maps is not None:
            self.maps.changed.connect(self.cache_changed)
            self.maps.failed.connect(self.cache_failed)
            self.maps.progress.connect(self.cache_progress)
        self.map_id = map_id
        self.selected_key = None
        self.selected_keys.clear()
        self.view.cancel_rubber()
        self.places = {place.id: place for place in MAPS[map_id][1]}
        if not self.compact:
            self.view.setAccessibleName(f"{MAPS[map_id][0]}互动地图")
            self.add.setChecked(False)
            with QSignalBlocker(self.search):
                self.search.clear()
        self.rebuild()

    def rebuild(self, *, preserve_view: bool = False) -> None:
        center = None
        if preserve_view and not self.view.in_overview:
            center = self.view.mapToScene(self.view.viewport().rect().center())
        scene = self.view.scene()
        scene.clear()
        self.markers.clear()
        self.meta.clear()
        self.wiki = self.maps is not None and self.maps.loaded
        if self.overlay_button is not None:
            self.overlay_button.setEnabled(self.wiki)
            self.overlay_button.setToolTip(
                "在桌面上显示当前地图的图注。" if self.wiki else "缓存当前地图后可使用悬浮图层。"
            )
        self.view.set_map_background(self.maps.pixmap if self.wiki else None)
        if self.wiki:
            self.view.set_bounds(WIKI_BOUNDS)
            self.view.set_placeholder()
            self.draw_wiki_markers()
        else:
            self.view.set_bounds(MAP_BOUNDS)
            if self.map_id != DEFAULT_MAP_ID:
                action = (
                    "点击「缓存地图」下载 Wiki 底图与图层。"
                    if self.cache_button is not None
                    else "在原窗口缓存后即可离线查看。"
                )
                self.view.set_placeholder("尚未缓存这张地图", f"{MAPS[self.map_id][0]} · {action}")
            else:
                self.view.set_placeholder()
            self.draw_place_markers()
        self.draw_custom_markers()
        if not self.compact:
            self.rebuild_legend()
            self.rebuild_category_box()
            self.add.setEnabled(self.wiki or self.map_id == DEFAULT_MAP_ID)
            self.view.setAccessibleName(
                f"{MAPS[self.map_id][0]}{'互动地图' if self.wiki else '地图'}"
            )
        self.refresh_results()
        if center is None:
            self.view.overview()
        else:
            self.view.centerOn(center)
        self.update_cache_ui()

    def compound_label(self, chinese: str, english: str) -> str:
        language = self.preferences.options["map_label_language"]
        if language == "bilingual" and chinese and english and chinese != english:
            return f"{chinese}\n{english}"
        if language == "en":
            return english or chinese
        return chinese or english

    def draw_wiki_markers(self) -> None:
        if self.maps is None:
            return
        reference = self.maps.reference_markers
        primary = self.maps.primary_groups
        data = reference
        groups = [group for group in GROUP_ORDER if group in data]
        groups += sorted(group for group in data if group not in GROUP_ORDER)
        scene = self.view.scene()
        visible = self.preferences.options["map_layers"]
        for group in groups:
            if self.compact and group != "Compounds":
                continue
            entries = data.get(group)
            if not isinstance(entries, list):
                continue
            group_name, color, shape = group_style(group)
            size = GROUP_SIZES.get(group, 7)
            source = (reference_map_url(self.map_id)
                      if group in primary and group not in LOCAL_GROUPS else "")
            if source and group in REFERENCE_LAYERS and group != "Compounds":
                source += f"?layer={REFERENCE_LAYERS[group]}"
            for index, entry in enumerate(entries):
                if not isinstance(entry, list) or len(entry) < 2:
                    continue
                x, y = entry[0], entry[1]
                if group not in primary and group not in LOCAL_GROUPS:
                    # DataMaps measures along the map's rotated axes. The bitmap is north-up.
                    x, y = y, WIKI_BOUNDS.height() - x
                props = entry[2] if len(entry) > 2 and isinstance(entry[2], dict) else {}
                english = str(props.get("label") or "")
                note = str(props.get("desc") or "")
                place = self.compounds.get(search_key(english)) if group == "Compounds" and self.map_id == DEFAULT_MAP_ID else None
                chinese = ""
                if place is not None:
                    chinese = place.name
                    note = place.summary or note
                elif group == "Compounds":
                    chinese = COMPOUND_TRANSLATIONS.get(english, "")
                title = self.compound_label(chinese, english) if group == "Compounds" else english
                name = title.replace("\n", " · ") or f"{group_name} {index + 1}"
                label = title if group == "Compounds" and not self.compact else ""
                key = ("wiki", f"{group}:{index}")
                z = 4 if source else (3 if group == "Compounds" else 2)
                item = MarkerItem(color, shape, size, label=label, z=z)
                item.setPos(x, y)
                item.setOpacity(self.marker_opacity())
                tip = "\n".join(dict.fromkeys(part for part in (chinese, english, note) if part)) or name
                item.setToolTip(tip)
                item.setData(0, key)
                item.setVisible(group in visible)
                scene.addItem(item)
                self.markers[key] = (item, QColor(color))
                self.meta[key] = {
                    "name": name,
                    "chinese": chinese,
                    "english": english,
                    "note": note,
                    "group": group,
                    "group_name": group_name,
                    "article": str(props.get("article") or ""),
                    "reference_url": source,
                    "place": place,
                }

    def draw_place_markers(self) -> None:
        for place in self.places.values():
            key = ("place", place.id)
            title = self.compound_label(place.name, place.english_name)
            self.draw_marker(key, title, place.x, place.y, PLACE_COLOR)
            self.meta[key] = {
                "name": title.replace("\n", " · "),
                "chinese": place.name,
                "english": place.english_name,
                "note": place.summary,
                "group": "",
                "group_name": "",
                "article": "",
                "place": place,
            }

    def marker_opacity(self) -> float:
        return float(self.preferences.options["marker_opacity"])

    def apply_marker_opacity(self, opacity: float) -> None:
        for item, _color in self.markers.values():
            item.setOpacity(opacity)
        if self.overlay is not None and self.overlay.map_bounds is not None:
            self.refresh_overlay()

    def sync_opacity_slider(self) -> None:
        if self.compact or not hasattr(self, "opacity"):
            return
        value = round(self.preferences.options["marker_opacity"] * 100)
        with QSignalBlocker(self.opacity):
            self.opacity.setValue(value)
        self.opacity_value.setText(f"{self.opacity.value()}%")

    def opacity_changed(self, value: int) -> None:
        snapped = min(100, max(10, int(round(value / 5)) * 5))
        if snapped != value:
            with QSignalBlocker(self.opacity):
                self.opacity.setValue(snapped)
            value = snapped
        if hasattr(self, "opacity_value"):
            self.opacity_value.setText(f"{value}%")
        self.apply_marker_opacity(value / 100)
        if not self.opacity.isSliderDown():
            self.preferences.set_option("marker_opacity", round(value / 100, 2))

    def opacity_committed(self) -> None:
        self.preferences.set_option("marker_opacity", round(self.opacity.value() / 100, 2))

    def draw_custom_markers(self) -> None:
        if not self.wiki and self.map_id != DEFAULT_MAP_ID:
            return
        visible = set(self.preferences.options["map_layers"])
        opacity = self.marker_opacity()
        scene = self.view.scene()
        for marker in self.preferences.markers.values():
            if marker.map_id != self.map_id or not self.view.bounds.contains(marker.x, marker.y):
                continue
            category = self.preferences.marker_categories.get(marker.category_id)
            if category is None:
                continue
            key = ("marker", marker.id)
            item = MarkerItem(category.color, category.shape,
                              MARKER_BASE_SIZE * category.scale, label="", z=5)
            item.setPos(marker.x, marker.y)
            item.setOpacity(opacity)
            group = custom_layer_key(category.id)
            item.setVisible(group in visible)
            item.setToolTip(f"{marker.name}\n{category.name}")
            item.setData(0, key)
            scene.addItem(item)
            self.markers[key] = (item, QColor(category.color))
            self.meta[key] = {
                "name": marker.name,
                "chinese": "",
                "english": "",
                "note": "",
                "group": group,
                "group_name": category.name,
                "article": "",
                "reference_url": "",
                "place": None,
            }

    def refresh_markers(self) -> None:
        scene = self.view.scene()
        for key in [key for key in self.markers if key[0] == "marker"]:
            item, _color = self.markers.pop(key)
            scene.removeItem(item)
            self.meta.pop(key, None)
        self.draw_custom_markers()
        self.selected_keys = {key for key in self.selected_keys if key in self.markers}
        if self.selected_key not in self.markers:
            self.selected_key = None
        if not self.compact:
            self.rebuild_category_box()
        self.refresh_results()

    def draw_marker(self, key, name: str, x: float, y: float, color: QColor):
        scene = self.view.scene()
        tile = self.map_id == DEFAULT_MAP_ID and key[0] == "place"
        if tile:
            dot = scene.addRect(-101, -33, 202, 66)
            lines = name.splitlines()
            self.add_compound_label(dot, lines[0], 21 if len(lines) > 1 else 25,
                                    -10 if len(lines) > 1 else 0, QColor(self.view.colors.text))
            if len(lines) > 1:
                self.add_compound_label(dot, lines[1], 14, 15, QColor(self.view.colors.muted))
        else:
            dot = scene.addEllipse(-5, -5, 10, 10)
            dot.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        dot.setPos(x, y)
        dot.setOpacity(self.marker_opacity())
        tip = f"{self.places[key[1]].name}\n{self.places[key[1]].english_name}" if tile else name
        dot.setToolTip(tip)
        dot.setData(0, key)
        if not tile and not self.compact and key[0] == "place":
            label = QGraphicsSimpleTextItem(name, dot)
            label.setBrush(color)
            label.setPos(7, -9)
        self.markers[key] = (dot, color)
        return dot

    @staticmethod
    def add_compound_label(tile, text, size, y, color):
        label = QGraphicsSimpleTextItem(tile)
        label.setData(1, y > 0)
        font = QFont()
        font.setPixelSize(size)
        while size > 12 and QFontMetrics(font).horizontalAdvance(text) > 184:
            size -= 1
            font.setPixelSize(size)
        label.setFont(font)
        label.setText(QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, 184))
        label.setBrush(color)
        label.setPos(-label.boundingRect().width() / 2, y - label.boundingRect().height() / 2)

    def rebuild_legend(self) -> None:
        if self.legend is None or self.legend_title is None:
            return
        self.legend.setVisible(self.wiki)
        self.legend_title.setVisible(self.wiki)
        if hasattr(self, "sidebar_layout"):
            self.sidebar_layout.setStretch(self.sidebar_stretch_index, 0 if self.wiki else 1)
        with QSignalBlocker(self.legend):
            scroll = self.legend.verticalScrollBar().value()
            self.legend_rows.clear()
            self.legend.clear()
            if not self.wiki:
                return
            counts = Counter(data["group"] for data in self.meta.values()
                             if not str(data["group"]).startswith("custom:"))
            groups = [group for group in GROUP_ORDER if counts[group]]
            groups.extend(sorted(counts.keys() - GROUP_STYLES.keys()))
            for group in groups:
                count = counts[group]
                name, color, shape = group_style(group)
                row = QTreeWidgetItem([f"{name}  {count}"])
                row.setIcon(0, shape_icon(color, shape))
                row.setToolTip(0, f"{name} · {count} 个标记")
                row.setData(0, Qt.ItemDataRole.UserRole, group)
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                self.legend_rows[group] = row
                self.legend.addTopLevelItem(row)
                row.setFirstColumnSpanned(True)
            self.sync_legend_checks(self.preferences.options["map_layers"])
            self.legend.verticalScrollBar().setValue(scroll)

    def sync_legend_checks(self, visible: list[str]) -> None:
        if self.legend is None:
            return
        with QSignalBlocker(self.legend):
            for group, item in self.legend_rows.items():
                item.setCheckState(0, Qt.CheckState.Checked if group in visible else Qt.CheckState.Unchecked)

    def active_category(self) -> MarkerCategory | None:
        if self.active_category_id is None:
            return None
        return self.preferences.marker_categories.get(self.active_category_id)

    def build_marker_box(self) -> None:
        self.marker_box = QFrame()
        self.marker_box.setObjectName("markerBox")
        box = QVBoxLayout(self.marker_box)
        box.setContentsMargins(12, 10, 12, 12)
        box.setSpacing(8)
        header = QHBoxLayout()
        title = QLabel("我的图注")
        title.setObjectName("sectionLabel")
        header.addWidget(title)
        self.category_count = QLabel()
        self.category_count.setObjectName("markerCount")
        header.addWidget(self.category_count)
        header.addStretch()
        self.new_category_button = self.marker_tool("新建图注", self.create_category)
        header.addWidget(self.new_category_button)
        box.addLayout(header)

        self.category_empty = QLabel("创建图注，记录地图上的位置")
        self.category_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.category_empty.setObjectName("markerEmpty")
        box.addWidget(self.category_empty)
        self.first_category = QPushButton("新建图注")
        self.first_category.clicked.connect(self.create_category)
        box.addWidget(self.first_category)

        self.categories = QTreeWidget()
        self.categories.setObjectName("markerCategories")
        self.categories.setAccessibleName("我的图注分类")
        self.categories.setHeaderHidden(True)
        self.categories.setRootIsDecorated(False)
        self.categories.setUniformRowHeights(True)
        self.categories.setExpandsOnDoubleClick(False)
        self.categories.setIconSize(QSize(18, 18))
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.categories.itemChanged.connect(self.category_item_changed)
        self.categories.currentItemChanged.connect(self.category_activated)
        self.categories.itemDoubleClicked.connect(lambda *_: self.edit_category())
        self.categories.setColumnCount(3)
        columns = self.categories.header()
        columns.setStretchLastSection(False)
        columns.setMinimumSectionSize(16)
        columns.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        columns.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        columns.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        columns.resizeSection(2, 30)
        self.categories.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.categories.customContextMenuRequested.connect(self.category_context_menu)
        self.category_menu = QMenu(self.categories)
        self.category_edit = self.category_menu.addAction("编辑图注", self.edit_category)
        self.category_menu.addSeparator()
        self.category_delete = self.category_menu.addAction("删除图注", self.delete_category)
        box.addWidget(self.categories)

        self.add = QPushButton("添加标记")
        self.add.setCheckable(True)
        self.add.toggled.connect(self.toggle_placement)
        box.addWidget(self.add)
        for action in (self.add, self.first_category):
            action.setObjectName("markerAction")
            action.setMinimumHeight(34)

        self.marker_actions = QFrame()
        self.marker_actions.setObjectName("markerActions")
        actions = QHBoxLayout(self.marker_actions)
        actions.setContentsMargins(0, 5, 0, 0)
        actions.setSpacing(4)
        self.selection_count = QLabel()
        self.selection_count.setObjectName("markerCount")
        actions.addWidget(self.selection_count, 1)
        self.rename = self.marker_tool("重命名标记", self.rename_marker)
        self.remove = self.marker_tool("删除选中的标记", self.remove_selected_markers)
        self.remove.setObjectName("markerDelete")
        actions.addWidget(self.rename)
        actions.addWidget(self.remove)
        self.actions_expanded = False
        self.marker_actions.hide()
        box.addWidget(self.marker_actions)
        self.action_animation = QPropertyAnimation(self.marker_actions, b"maximumHeight", self)
        self.action_animation.setDuration(150)
        self.action_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.action_animation.finished.connect(self.finish_marker_animation)
        self.sync_marker_icons()

    @staticmethod
    def marker_tool(label, callback) -> QToolButton:
        button = QToolButton()
        button.setObjectName("markerTool")
        button.setAccessibleName(label)
        button.setToolTip(label)
        button.setFixedSize(30, 30)
        button.setIconSize(QSize(18, 18))
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.clicked.connect(callback)
        return button

    def sync_marker_icons(self) -> None:
        colors = self.view.colors
        for button in (self.first_category, self.new_category_button):
            button.setIcon(glyph("plus", colors.accent))
        self.add.setIcon(glyph("close" if self.add.isChecked() else "pin", colors.accent))
        self.rename.setIcon(glyph("edit", colors.muted))
        delete = QIcon(glyph("trash", colors.muted))
        for size in delete.availableSizes():
            delete.addPixmap(glyph("trash", colors.danger).pixmap(size), QIcon.Mode.Active)
        self.remove.setIcon(delete)
        self.category_edit.setIcon(glyph("edit", colors.text))
        self.category_delete.setIcon(glyph("trash", colors.danger))
        for row in self.category_rows.values():
            row.setForeground(1, QColor(colors.muted))
            self.categories.itemWidget(row, 2).setIcon(glyph("more", colors.text))

    def category_context_menu(self, point: QPoint) -> None:
        row = self.categories.itemAt(point)
        if row is not None:
            self.show_category_menu(row, self.categories.viewport().mapToGlobal(point))

    def show_category_menu(self, row, position=None) -> None:
        self.categories.setCurrentItem(row, 0)
        if position is None:
            button = self.categories.itemWidget(row, 2)
            position = button.mapToGlobal(button.rect().bottomLeft())
        self.category_menu.popup(position)

    def update_marker_actions(self, count: int) -> None:
        single = self.selected_marker() is not None
        self.rename.setEnabled(single)
        self.remove.setEnabled(bool(count))
        if count:
            self.selection_count.setText(f"已选中 {count} 个标记")
            self.rename.setVisible(single)
        if bool(count) == self.actions_expanded:
            return
        self.actions_expanded = bool(count)
        self.action_animation.stop()
        start = 0 if self.marker_actions.isHidden() else self.marker_actions.height()
        self.marker_actions.show()
        self.action_animation.setStartValue(start)
        self.action_animation.setEndValue(self.marker_actions.sizeHint().height() if count else 0)
        self.action_animation.start()

    def finish_marker_animation(self) -> None:
        if not self.actions_expanded:
            self.marker_actions.hide()

    def rebuild_category_box(self) -> None:
        if self.compact or not hasattr(self, "categories"):
            return
        counts = Counter(marker.category_id for marker in self.preferences.markers.values()
                         if marker.map_id == self.map_id)
        categories = list(self.preferences.marker_categories.values())
        ids = {category.id for category in categories}
        if self.active_category_id not in ids:
            self.active_category_id = categories[0].id if categories else None
        visible = set(self.preferences.options["map_layers"])
        with QSignalBlocker(self.categories):
            scroll = self.categories.verticalScrollBar().value()
            self.categories.clear()
            self.category_rows.clear()
            current_row = None
            for category in categories:
                count = counts.get(category.id, 0)
                row = QTreeWidgetItem([category.name, str(count)])
                row.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                row.setIcon(0, category_icon(category, canvas=18))
                row.setToolTip(0, f"{category.name} · 当前地图 {count} 个标记")
                row.setData(0, Qt.ItemDataRole.UserRole, category.id)
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(0, Qt.CheckState.Checked
                                  if custom_layer_key(category.id) in visible else Qt.CheckState.Unchecked)
                self.categories.addTopLevelItem(row)
                self.category_rows[category.id] = row
                more = self.marker_tool(f"管理图注「{category.name}」",
                                        lambda checked=False, item=row: self.show_category_menu(item))
                more.setFixedHeight(34)
                self.categories.setItemWidget(row, 2, more)
                if category.id == self.active_category_id:
                    current_row = row
            if current_row is not None:
                self.categories.setCurrentItem(current_row)
            self.categories.setFixedHeight(min(len(categories), 4) * 34)
            self.categories.verticalScrollBar().setValue(scroll)
        self.categories.setVisible(bool(categories))
        self.category_empty.setVisible(not categories)
        self.first_category.setVisible(not categories)
        self.category_count.setText(str(len(categories)))
        for widget in (self.new_category_button, self.category_count, self.add):
            widget.setVisible(bool(categories))
        self.sync_marker_icons()

    def sync_category_checks(self, visible) -> None:
        if self.compact or not hasattr(self, "categories"):
            return
        visible = set(visible)
        with QSignalBlocker(self.categories):
            for category_id, row in self.category_rows.items():
                checked = custom_layer_key(category_id) in visible
                row.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def category_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        category_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(category_id, str):
            return
        visible = set(self.preferences.options["map_layers"])
        layer_key = custom_layer_key(category_id)
        if item.checkState(0) == Qt.CheckState.Checked:
            visible.add(layer_key)
        else:
            visible.discard(layer_key)
        if not self.preferences.set_option("map_layers", sorted(visible)):
            self.apply_layers()

    def category_activated(self, current: QTreeWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        category_id = current.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(category_id, str) and category_id in self.preferences.marker_categories:
            self.active_category_id = category_id

    def toggle_legend(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        group = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(group, str):
            return
        visible = set(self.preferences.options["map_layers"])
        if item.checkState(0) == Qt.CheckState.Checked:
            visible.add(group)
        else:
            visible.discard(group)
        if not self.preferences.set_option("map_layers", sorted(visible)):
            self.apply_layers()

    def apply_layers(self) -> None:
        visible = self.preferences.options["map_layers"]
        for key, (marker, _color) in self.markers.items():
            if key[0] == "place":
                continue
            marker.setVisible(self.meta[key]["group"] in visible)
        if self.wiki:
            self.sync_legend_checks(visible)
        if not self.compact:
            self.sync_category_checks(visible)
        self.refresh_results()

    def request_cache(self) -> None:
        if self.maps is not None:
            self.maps.request()

    def copy_map_marker(self, key, item, color) -> MarkerItem:
        if isinstance(item, MarkerItem):
            shape, size, label, z = item.shape_name, item.size, item.label, item.base_z
        else:
            shape, size, label, z = "circle", 10, self.meta[key]["name"], 5
        marker = MarkerItem(color.name(), shape, size, label, z)
        marker.setPos(item.pos())
        marker.setOpacity(item.opacity())
        return marker

    def refresh_overlay(self) -> None:
        if self.overlay is None:
            return
        if not self.wiki:
            self.overlay.clear_layer()
            return
        markers = (self.copy_map_marker(key, item, color)
                   for key, (item, color) in self.markers.items() if item.isVisible())
        self.overlay.set_live_markers(markers, WIKI_BOUNDS, self.map_id)
        self.overlay.set_quick_marks(self.quick_marks.marks(self.map_id), self.map_id)

    def show_recognized_map(self, map_id, screen, valid):
        cache = self.map_caches.for_map(map_id)
        if not cache.loaded or not valid():
            return False
        # Prepare only this page. Publish to disk and the compact page once
        # the locked window has accepted the correct layer and is still valid.
        previous = self.map_id
        trace = self.auto_controller.trace if self.auto_controller else None
        switched = previous != map_id
        accepted = False
        result = "显示失败"
        self.auto_switching = True
        try:
            if switched:
                self._apply_map(map_id)
            if not self._display_recognized_layer(map_id, screen, valid, switched):
                return False
            if switched:
                if self.preferences.options["map_id"] != previous:
                    result = "选图已变更"
                    return False
                if not self.preferences.set_option("map_id", map_id):
                    result = "保存失败"
                    return False
            accepted = True
            result = "切图成功" if switched else "同图复用"
            return True
        finally:
            try:
                if not accepted:
                    if self.overlay is not None and self.overlay.layer_map_id == map_id:
                        self.overlay.hide()
                    if switched:
                        self._apply_map(self.preferences.options["map_id"])
                if trace is not None:
                    trace.selection_result = result
                    trace.final_map = self.map_id
                    trace.restored = switched and not accepted and self.map_id == previous
            finally:
                self.auto_switching = False
                if switched and self.overlay is not None:
                    self.overlay.pending_selection = False
                    if accepted:
                        self.overlay.update()

    def _display_recognized_layer(self, map_id, screen, valid, switched):
        if self.map_id != map_id or not self.wiki or not valid():
            return False
        overlay = self.get_overlay()
        if not overlay.has_layer():
            self.refresh_overlay()
        if not overlay.has_layer() or overlay.layer_map_id != map_id:
            return False
        if not overlay.aligned:
            overlay.reset_alignment()
            overlay.setGeometry(default_overlay_geometry(screen.geometry()))
        elif overlay.screen() != screen:
            previous = overlay.screen()
            if previous:
                self.overlay_calibrations[previous.name()] = (
                    overlay.geometry(), overlay.zoom_factor, overlay.offset)
            saved = self.overlay_calibrations.get(screen.name())
            if saved and screen.geometry().intersects(saved[0]):
                geometry, overlay.zoom_factor, overlay.offset = saved
                overlay.setGeometry(geometry)
            else:
                overlay.reset_alignment()
                overlay.setGeometry(default_overlay_geometry(screen.geometry()))
        version = overlay.layer_version
        if not valid() or version != overlay.layer_version or overlay.layer_map_id != map_id:
            return False
        # Until preferences are committed, even a synchronous paint only clears the window.
        overlay.pending_selection = switched
        overlay.trace = self.auto_controller.trace if self.auto_controller else None
        if overlay.trace is not None:
            overlay.trace.record_layer(overlay)
        overlay.lock()
        return (overlay.isVisible() and overlay.display_version == version
                and overlay.layer_map_id == map_id and valid())

    def open_map_overlay(self) -> None:
        if self.auto_controller:
            self.auto_controller.cancel()
        if not self.wiki:
            return
        overlay = self.get_overlay()
        if overlay.has_layer():
            overlay.edit()
            return
        self.refresh_overlay()
        position = QCursor.pos() if self.overlay_from_hotkey else self.pos()
        self.overlay_from_hotkey = False
        screen = QApplication.screenAt(position) or self.screen() or QApplication.primaryScreen()
        overlay.start_alignment(default_overlay_geometry(screen.geometry()))

    def edit_map_overlay(self) -> bool:
        """Show the overlay controls without changing the selected map."""
        if not self.wiki:
            return False
        overlay = self.get_overlay()
        if overlay.has_layer():
            overlay.edit()
        else:
            self.open_map_overlay()
        return True

    def get_overlay(self) -> MapOverlay:
        if self.overlay is None:
            self.overlay = MapOverlay.acquire(self)
            self.overlay.set_shortcut_label(self.overlay_shortcut)
        return self.overlay

    def set_overlay_shortcut(self, label: str) -> None:
        self.overlay_shortcut = label
        if self.overlay is not None:
            self.overlay.set_shortcut_label(label)

    def add_quick_mark_at_global(self, global_pos) -> QuickMark | None:
        overlay = self.overlay
        if overlay is None or not overlay.isVisible() or not overlay.has_layer():
            return None
        point = overlay.scene_point_for_mark(global_pos)
        if point is None:
            overlay.show_feedback("光标不在地图内")
            return None
        mark = self.quick_marks.add(self.map_id, point.x(), point.y())
        if mark is None:
            overlay.show_feedback("临时标记数量已达上限")
            return None
        self.refresh_overlay()
        overlay.show_feedback(f"已添加标点 {mark.number}", QPointF(mark.x, mark.y))
        return mark

    def remove_quick_mark_at_global(self, global_pos, threshold: float = 14.0) -> QuickMark | None:
        overlay = self.overlay
        if overlay is None or not overlay.isVisible() or not overlay.has_layer():
            return None
        if overlay.scene_point_for_mark(global_pos) is None:
            overlay.show_feedback("光标不在地图内")
            return None
        nearest = overlay.quick_mark_at(global_pos, threshold)
        if nearest is None:
            overlay.show_feedback("光标附近没有快捷标记")
            return None
        removed = self.quick_marks.remove(nearest.id)
        self.refresh_overlay()
        overlay.show_feedback(f"已移除标点 {nearest.number}")
        return removed

    def clear_quick_marks(self) -> int:
        overlay = self.overlay
        if overlay is None or not overlay.isVisible() or not overlay.has_layer():
            return 0
        count = self.quick_marks.clear(self.map_id)
        self.refresh_overlay()
        overlay.show_feedback(f"已清除 {count} 个临时标记")
        return count

    def toggle_map_overlay(self, from_hotkey: bool = False) -> bool:
        if not self.wiki:
            return False
        if self.overlay is not None and self.overlay.has_layer():
            self.overlay.toggle_visibility()
        else:
            self.overlay_from_hotkey = from_hotkey
            self.open_map_overlay()
        return True

    def cache_changed(self) -> None:
        self.cache_message = ""
        self.rebuild()

    def cache_failed(self, message: str) -> None:
        self.cache_message = ""
        self.update_cache_ui()

    def cache_progress(self, message: str) -> None:
        self.cache_message = message
        self.update_cache_ui()

    def toggle_cache_details(self, _link: str) -> None:
        self.cache_details.setVisible(self.cache_details.isHidden())

    def update_cache_ui(self) -> None:
        self._refresh_map_tabs()
        if self.cache_button is None:
            return
        available = self.maps is not None
        self.cache_button.setVisible(available)
        if not available:
            self.cache_status.hide()
            self.cache_details.hide()
            self.cache_feedback.hide()
            self.source_rule.setVisible(False)
            self.source_title.setVisible(False)
            return
        loaded = self.maps.loaded
        pending = self.maps.pending
        if pending:
            action, tooltip = "正在缓存", "正在从 Hunt: Showdown Wiki 下载当前地图。"
        elif loaded:
            action, tooltip = "更新地图", "从 Hunt: Showdown Wiki 更新当前地图。"
        else:
            action, tooltip = "缓存地图", "从 Hunt: Showdown Wiki 缓存当前地图，供离线查看。"
        self.cache_button.setEnabled(not pending)
        self.cache_button.setText(action)
        self.cache_button.setToolTip(tooltip)
        self.cache_status.setVisible(available and loaded)
        if available and loaded:
            accent = PALETTES[self.preferences.options["theme"]].accent
            self.cache_status.setText(f'已缓存 · <a href="details" style="color:{accent}">来源与许可</a>')
            fetched = str((self.maps.data or {}).get("fetched") or "")[:10]
            revision = f"Wiki 修订 {self.maps.revision}"
            if fetched:
                revision += f" · {fetched}"
            details = [revision, "底图版权归 Crytek 所有。"]
            if self.maps.markers:
                details.append("Wiki 点位来自 Hunt: Showdown Wiki（CC BY-SA 4.0）。")
            if self.maps.reference_markers:
                details.append(f"参考点位来自 Before The Hunt（数据版本 {self.maps.reference_version}）。")
            self.cache_details.setText("\n".join(details))
        else:
            self.cache_details.hide()

        feedback = ""
        if pending:
            feedback = self.cache_message or "正在读取 Wiki 数据…"
        elif self.maps.error:
            feedback = f"缓存失败：{self.maps.error[:160]}"
        self.cache_feedback.setText(feedback)
        self.cache_feedback.setVisible(available and bool(feedback))
        # Keep the source section out of the way until there is something to
        # say; an empty heading with a divider reads as a loading failure.
        source_visible = available and (loaded or pending or bool(feedback))
        self.source_rule.setVisible(source_visible)
        self.source_title.setVisible(source_visible)

    def activate_marker(self, key: tuple) -> None:
        entry = self.markers.get(key)
        if entry is None or not entry[0].isVisible():
            return
        if not self.compact or key[0] == "marker":
            self.selected_key = key
            self.selected_keys = {key}
            if self.compact:
                for index in range(self.results.count()):
                    result = self.results.item(index)
                    if self.item_key(result) == key:
                        with QSignalBlocker(self.results):
                            self.results.setCurrentItem(result)
                        break
            self.update_selection()
        self.view.locate(entry[0].pos())

    def toggle_marker(self, key: tuple) -> None:
        entry = self.markers.get(key)
        if entry is None or not entry[0].isVisible():
            return
        if key[0] != "marker":
            self.activate_marker(key)
            return
        if key in self.selected_keys:
            self.selected_keys.discard(key)
            if self.selected_key == key:
                self.selected_key = next(iter(self.selected_keys), None)
        else:
            self.selected_keys.add(key)
            self.selected_key = key
        self.update_selection()

    def select_area(self, rect: QRectF) -> None:
        keys = [key for key, (item, _color) in self.markers.items()
                if key[0] == "marker" and item.isVisible() and rect.contains(item.pos())]
        self.selected_keys = set(keys)
        self.selected_key = keys[0] if len(keys) == 1 else None
        self.update_selection()

    def clear_marker_selection(self) -> None:
        if not self.selected_keys and self.selected_key is None:
            return
        self.selected_keys.clear()
        self.selected_key = None
        if self.compact:
            self.refresh_pin_results()
        self.update_selection()

    def selected_marker(self) -> MapMarker | None:
        if len(self.selected_keys) != 1:
            return None
        key = next(iter(self.selected_keys))
        if key[0] != "marker":
            return None
        return self.preferences.markers.get(key[1])

    def selected_marker_ids(self) -> list[str]:
        return [key[1] for key in self.selected_keys if key[0] == "marker"]

    def activate_suggestion(self, index: QModelIndex) -> None:
        if index.isValid():
            kind, entry_id = index.data(Qt.ItemDataRole.UserRole)
            self.activate_marker((kind, entry_id))

    def select_pin_result(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            self.activate_marker(self.item_key(item))
        else:
            self.selected_key = None
            self.selected_keys.clear()
            self.update_selection()

    @staticmethod
    def item_key(item: QListWidgetItem):
        kind, entry_id = item.data(Qt.ItemDataRole.UserRole)
        return kind, entry_id

    def refresh_results(self) -> None:
        if self.selected_key is not None:
            entry = self.markers.get(self.selected_key)
            if entry is None or not entry[0].isVisible():
                self.selected_key = None
        self.selected_keys = {key for key in self.selected_keys
                              if key in self.markers and self.markers[key][0].isVisible()}
        if self.selected_key not in self.selected_keys:
            self.selected_key = None
        if self.compact:
            self.refresh_pin_results()
        else:
            self.refresh_suggestions()
        self.update_selection()
        self.update_hint()
        if self.overlay is not None and self.overlay.map_bounds is not None:
            self.refresh_overlay()

    def refresh_pin_results(self) -> None:
        with QSignalBlocker(self.results):
            self.results.clear()
            for key, (item, color) in self.markers.items():
                if key[0] != "marker" or not item.isVisible():
                    continue
                result = QListWidgetItem(self.meta[key]["name"])
                foreground = (QColor(self.view.colors.text)
                              if self.preferences.options["theme"] == "atlas" else color)
                result.setForeground(foreground)
                result.setToolTip(item.toolTip())
                result.setData(Qt.ItemDataRole.UserRole, key)
                self.results.addItem(result)
                if key == self.selected_key:
                    self.results.setCurrentItem(result)

    def search_changed(self) -> None:
        self.refresh_suggestions(show_popup=True)
        self.update_hint()

    def refresh_suggestions(self, *, show_popup: bool = False) -> None:
        popup = self.completer.popup()
        keep_open = (show_popup or popup.isVisible()) and self.search.hasFocus()
        self.suggestions.clear()
        query = search_key(self.search.text())
        if not query:
            popup.hide()
            return

        matches = []
        for key, (marker, color) in self.markers.items():
            if not marker.isVisible():
                continue
            data = self.meta[key]
            fields = [search_key(str(data.get(field) or ""))
                      for field in ("name", "english", "chinese", "note", "group_name")]
            names = fields[:3]
            if query in names:
                rank = 0
            elif any(name.startswith(query) for name in names):
                rank = 1
            elif any(query in name for name in names):
                rank = 2
            elif query in " ".join(fields):
                rank = 3
            else:
                continue
            result = QStandardItem(data["name"])
            result.setForeground(QColor(self.view.colors.text) if self.preferences.options["theme"] == "atlas" else color)
            result.setToolTip(marker.toolTip())
            result.setData(key, Qt.ItemDataRole.UserRole)
            matches.append((rank, result))
        for _, result in sorted(matches, key=lambda match: match[0]):
            self.suggestions.appendRow(result)
        if matches and keep_open:
            self.completer.complete()
            popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        else:
            popup.hide()

    def update_selection(self) -> None:
        key = self.selected_key
        for marker_key, (marker, color) in self.markers.items():
            selected = marker_key in self.selected_keys or marker_key == key
            if isinstance(marker, MarkerItem):
                marker.set_selected(selected)
            elif self.map_id == DEFAULT_MAP_ID and marker_key[0] == "place":
                colors = self.view.colors
                marker.setPen(QPen(QColor(colors.accent if selected else colors.line), 2 if selected else 1))
                marker.setBrush(QColor(colors.selected if selected else colors.panel))
                for label in marker.childItems():
                    label.setBrush(QColor(colors.muted if label.data(1) else colors.text))
                marker.setZValue(1 if selected else 0)
            else:
                marker.setPen(QPen(QColor("#ffffff") if selected else QColor("#1c2521"), 2 if selected else 1.5))
                marker.setZValue(3 if selected else 2)
                marker.setBrush(color)
        if not self.compact:
            marker_count = len(self.selected_marker_ids())
            self.update_marker_actions(marker_count)
            data = self.meta.get(key, {}) if key else {}
            if len(self.selected_keys) > 1:
                details = f"已选中 {len(self.selected_keys)} 个标记"
            else:
                fields = ("chinese", "english", "note")
                parts = [str(data.get(field) or "") for field in fields]
                details = "\n".join(part for part in parts if part)
                if not details and data:
                    details = str(data.get("group_name") or "")
            self.place_details.setText(details)
            duplicate_count = marker_count > 1 and marker_count == len(self.selected_keys)
            self.place_details.setVisible(bool(details) and not duplicate_count)
            self.update_wiki_link(data)

    def update_wiki_link(self, data: dict) -> None:
        if self.map_id not in MAP_DEFINITIONS:
            self.wiki_link.setVisible(False)
            return
        self.wiki_link.setVisible(True)
        article = str(data.get("article") or "")
        reference_url = data.get("reference_url")
        if reference_url:
            url = reference_url
            text = "在 Before The Hunt 查看来源 ↗"
        elif article:
            url = WIKI_BASE + quote(article.replace(" ", "_"), safe="/")
            text = "查看选中标记的 Wiki 条目 ↗"
        else:
            title = MAP_DEFINITIONS[self.map_id].wiki_title.replace(" ", "_")
            url = f"{WIKI_BASE}Maps/{quote(title)}#Interactive_Map"
            text = "打开 Wiki 互动地图 ↗"
        accent = PALETTES[self.preferences.options["theme"]].accent
        self.wiki_link.setText(f'<a style="color:{accent}" href="{url}">{text}</a>')

    def update_hint(self) -> None:
        if self.compact:
            count = self.results.count()
            self.results.setVisible(count > 0)
            if count > 0:
                row_height = self.results.sizeHintForRow(0)
                self.results.setFixedHeight(min(count, 2) * row_height + 4)
            self.hint.setVisible(count == 0)
            self.hint.setText("暂无个人标记，可在主窗口添加。")
        elif self.view.placing:
            self.hint.setText("点击图内位置放置标记，或按 Esc 取消。")
        elif search_key(self.search.text()) and self.suggestions.rowCount() == 0:
            self.hint.setText("未找到匹配地点或标记。")
        elif self.wiki:
            self.hint.setText("右键拖动平移 · 左键框选 · 滚轮缩放。")
        elif self.map_id == DEFAULT_MAP_ID:
            if self.maps is not None:
                self.hint.setText(
                    "当前为原创示意图。点击「缓存地图」可显示 Wiki 底图与全部标记。"
                )
            else:
                self.hint.setText("据点按英文名排列，图上位置与游戏方位无关。右键拖动平移，滚轮缩放。")
        else:
            self.hint.setText("点击「缓存地图」下载 Wiki 底图，缓存后可离线查看。")

    def toggle_placement(self, enabled: bool) -> None:
        if enabled and self.active_category() is None:
            self.create_category()
            if self.active_category() is None:
                with QSignalBlocker(self.add):
                    self.add.setChecked(False)
                enabled = False
        self.view.set_placement(enabled)
        self.add.setText("取消添加" if enabled else "添加标记")
        self.add.setIcon(glyph("close" if enabled else "pin", self.view.colors.accent))
        self.update_hint()

    def ask_name(self, title: str, default: str = "") -> str | None:
        name, accepted = get_text(self, title, "标记名称", default)
        return name.strip()[:48] if accepted else None

    def add_marker_at(self, point: QPointF) -> None:
        self.add.setChecked(False)
        category = self.active_category()
        if category is None:
            self.create_category()
            category = self.active_category()
            if category is None:
                return
        self.search.clear()
        self.preferences.add_marker(category.id, "", point.x(), point.y(),
                                    self.map_id, reveal=True)

    def rename_marker(self) -> None:
        marker = self.selected_marker()
        if marker is None:
            return
        name = self.ask_name("重命名标记", marker.name)
        if name is not None and name != marker.name:
            if not self.compact:
                self.search.clear()
            self.preferences.rename_marker(marker.id, name)

    def remove_selected_markers(self) -> None:
        if self.compact:
            return
        ids = self.selected_marker_ids()
        if not ids:
            return
        if len(ids) == 1:
            marker = self.preferences.markers.get(ids[0])
            label = f"删除「{marker.name}」？" if marker is not None else "删除该标记？"
        else:
            label = f"删除选中的 {len(ids)} 个标记？"
        if MessageDialog.confirm(self, "删除标记", label,
                                 accept="删除", reject="取消", destructive=True):
            self.preferences.remove_markers(ids)

    def create_category(self) -> None:
        if self.compact:
            return
        suggested = self.preferences.next_category_name()
        color = MARKER_COLORS[len(self.preferences.marker_categories) % len(MARKER_COLORS)]
        dialog = CategoryDialog(self, "新建图注", suggested_name=suggested, default_color=color)
        if not dialog.exec():
            return
        name, shape, color, scale = dialog.values()
        category = self.preferences.add_category(name, shape, color, scale)
        if category is not None:
            self.active_category_id = category.id
            self.rebuild_category_box()
            self.categories.scrollToItem(self.category_rows[category.id])

    def edit_category(self) -> None:
        if self.compact:
            return
        category = self.active_category()
        if category is None:
            return
        dialog = CategoryDialog(self, "编辑图注", category=category)
        if not dialog.exec():
            return
        name, shape, color, scale = dialog.values()
        if self.preferences.update_category(category.id, name=name, shape=shape,
                                            color=color, scale=scale):
            self.rebuild_category_box()

    def delete_category(self) -> None:
        if self.compact:
            return
        category = self.active_category()
        if category is None:
            return
        count = self.preferences.category_marker_count(category.id)
        if MessageDialog.confirm(self, "删除图注", f"删除图注「{category.name}」及其 {count} 个标记？",
                                 accept="删除", reject="取消", destructive=True):
            self.preferences.remove_category(category.id)
