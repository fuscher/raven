from collections import Counter
from urllib.parse import quote

from PySide6.QtCore import QModelIndex, QPoint, QPointF, QRect, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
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
    QComboBox,
    QCompleter,
    QFrame,
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHeaderView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .library import DEFAULT_MAP_ID, MapPin, Preferences, search_key
from .map_overlay import MapOverlay
from .map_places import COMPOUND_TRANSLATIONS, STILLWATER
from .map_preview import MapPreview
from .wiki_map import GROUP_STYLES, MAP_DEFINITIONS, REFERENCE_LAYERS, WIKI_BOUNDS, WikiMapCache, group_style, reference_map_url

MAPS = {
    DEFAULT_MAP_ID: ("静水河湾", STILLWATER),
    **{key: (entry.name, ()) for key, entry in MAP_DEFINITIONS.items() if key != DEFAULT_MAP_ID},
}
MAP_BOUNDS = QRectF(0, 0, 960, 600)
PLACE_COLOR = QColor("#e4dfc7")
PIN_COLOR = QColor("#efa77b")
WIKI_BASE = "https://huntshowdown.wiki.gg/wiki/"
GROUP_ORDER = list(GROUP_STYLES)
EVENT_GROUPS = {"Event_Spawns": "活动据点", "DT_Spawns": "Devil's Trail", "RtH_Spawns": "Road to Hell"}
EVENT_HEADER_BRUSH = QBrush(QColor("#39322e"))
EVENT_ROW_BRUSH = QBrush(QColor("#303236"))
EVENT_COUNT_BRUSH = QBrush(QColor("#c5bbaf"))
GROUP_SIZES = {
    "Compounds": 15,
    "Boss_Lairs": 11,
    "Rotjaw_Spawns": 10,
    "Hellborn_Spawns": 10,
    "Extraction_Points": 10,
    "Spawn_Points": 6,
    "Watch_Tower": 7,
    "Hunting_Tower": 7,
    "Arsenals": 8,
    "Beetle_Spawns": 8,
    "Brute_Spawns": 8,
    "Easter_Eggs": 7,
    "Event_Spawns": 8,
    "DT_Spawns": 8,
    "RtH_Spawns": 8,
    "Cash_Registers": 8,
    "Workbenches": 9,
    "Supply_Points": 10,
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
    else:
        path.addEllipse(QPointF(0, 0), half, half)
    return path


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


def event_disclosure_icon(expanded: bool) -> QIcon:
    pixmap = QPixmap(28, 28)
    pixmap.fill(Qt.GlobalColor.transparent)
    points = ((6, 11), (14, 19), (22, 11)) if expanded else ((11, 6), (19, 14), (11, 22))
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#eab991"), 3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))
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

    def __init__(self):
        super().__init__()
        self.setObjectName("mapView")
        self.setAccessibleName("互动地图")
        self.bounds = MAP_BOUNDS
        self.setScene(QGraphicsScene(MAP_BOUNDS, self))
        self.setBackgroundBrush(QColor("#212c29"))
        self.map_background: QPixmap | None = None
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.in_overview = True
        self.placing = False
        self.placement_start: QPoint | None = None
        self.marker_start: QPoint | None = None

    def set_map_background(self, pixmap: QPixmap | None) -> None:
        self.map_background = pixmap
        self.viewport().update()

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        pixmap = self.map_background
        if pixmap is not None and not pixmap.isNull():
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(self.bounds, pixmap, QRectF(pixmap.rect()))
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

    def set_placement(self, enabled: bool) -> None:
        self.placing = enabled
        self.placement_start = None
        self.setDragMode(QGraphicsView.DragMode.NoDrag if enabled else QGraphicsView.DragMode.ScrollHandDrag)
        if enabled:
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
            self.setFocus()
        else:
            self.viewport().unsetCursor()

    def mousePressEvent(self, event):
        if self.placing and event.button() == Qt.MouseButton.LeftButton:
            self.placement_start = event.position().toPoint()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.marker_start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.placing and event.button() == Qt.MouseButton.LeftButton:
            start, self.placement_start = self.placement_start, None
            position = event.position().toPoint()
            if start is not None and (position - start).manhattanLength() < QApplication.startDragDistance():
                point = self.mapToScene(position)
                if self.bounds.contains(point):
                    self.point_requested.emit(point)
            event.accept()
            return
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            start, self.marker_start = self.marker_start, None
            position = event.position().toPoint()
            if start is None or (position - start).manhattanLength() >= QApplication.startDragDistance():
                return
            item = self.itemAt(position)
            while item is not None:
                key = item.data(0)
                if key is not None:
                    self.marker_requested.emit(tuple(key))
                    break
                item = item.parentItem()

    def keyPressEvent(self, event):
        if self.placing and event.key() == Qt.Key.Key_Escape:
            self.placement_cancelled.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class MapPage(QWidget):
    def __init__(self, preferences: Preferences, compact: bool, maps: WikiMapCache | None = None):
        super().__init__()
        self.preferences = preferences
        self.compact = compact
        self.map_caches = maps
        self.maps: WikiMapCache | None = None
        self.view = MapView()
        self.markers = {}
        self.meta = {}
        self.selected_key: tuple[str, str] | None = None
        self.places = {}
        self.map_id = ""
        self.wiki = False
        self.compounds = {
            search_key(place.english_name): place
            for place in STILLWATER
            if place.english_name
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        toolbar = QHBoxLayout()
        self.selector = QComboBox()
        self.selector.setAccessibleName("选择地图")
        for map_id, (name, _) in MAPS.items():
            self.selector.addItem(name, map_id)
        toolbar.addWidget(self.selector)
        self.cache_button: QPushButton | None = None
        self.preview_button: QPushButton | None = None
        self.overlay_button: QPushButton | None = None
        self.overlay: MapOverlay | None = None
        self.overlay_shortcut = ""
        if not compact and maps is not None:
            self.cache_button = QPushButton("缓存 Wiki 地图")
            self.cache_button.setToolTip("从 Hunt: Showdown Wiki 缓存当前地图，供离线查看。")
            self.cache_button.clicked.connect(self.request_cache)
            toolbar.addWidget(self.cache_button)
            self.preview_button = QPushButton("截图预览…")
            self.preview_button.setToolTip("把当前图层的图注投影到一张本地截图上。")
            self.preview_button.clicked.connect(self.open_map_preview)
            toolbar.addWidget(self.preview_button)
            self.overlay_button = QPushButton("悬浮图层…")
            self.overlay_button.setToolTip("直接在桌面上显示当前地图的图注。")
            self.overlay_button.clicked.connect(self.open_map_overlay)
            toolbar.addWidget(self.overlay_button)
        toolbar.addStretch()
        for label, description, factor in (("−", "缩小地图", 1 / 1.2), ("+", "放大地图", 1.2)):
            button = QPushButton(label)
            button.setAccessibleName(description)
            button.setToolTip(description)
            button.setFixedWidth(32)
            button.clicked.connect(lambda _checked, scale=factor: self.view.zoom(scale))
            toolbar.addWidget(button)
        overview = QPushButton("全图")
        overview.clicked.connect(self.view.overview)
        toolbar.addWidget(overview)
        layout.addLayout(toolbar)

        self.hint = QLabel()
        self.hint.setObjectName("subtitle")
        self.hint.setWordWrap(True)

        self.legend: QTreeWidget | None = None
        self.legend_rows: dict[str, QTreeWidgetItem] = {}
        self.event_legend: QTreeWidgetItem | None = None
        self.event_disclosure: QToolButton | None = None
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
            sidebar = QVBoxLayout(panel)
            sidebar.setContentsMargins(0, 0, 0, 0)
            sidebar.setSpacing(8)
            if self.cache_button is not None:
                self.cache_status = QLabel()
                self.cache_status.setObjectName("subtitle")
                self.cache_status.setTextFormat(Qt.TextFormat.RichText)
                self.cache_status.setTextInteractionFlags(
                    Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
                )
                self.cache_status.setText('已缓存 · <a href="details" style="color:#eab991">来源与许可</a>')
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
            self.legend_title.setObjectName("subtitle")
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
            self.legend.itemExpanded.connect(self.update_event_disclosure)
            self.legend.itemCollapsed.connect(self.update_event_disclosure)
            sidebar.addWidget(self.legend, 1)
            self.add = QPushButton("添加标记")
            self.add.setCheckable(True)
            self.add.toggled.connect(self.toggle_placement)
            sidebar.addWidget(self.add)
            actions = QHBoxLayout()
            self.rename = QPushButton("重命名")
            self.rename.clicked.connect(self.rename_pin)
            self.remove = QPushButton("删除")
            self.remove.clicked.connect(self.remove_pin)
            actions.addWidget(self.rename)
            actions.addWidget(self.remove)
            sidebar.addLayout(actions)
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
            sidebar.addStretch()
            scroller = QScrollArea()
            scroller.setWidgetResizable(True)
            scroller.setFrameShape(QFrame.Shape.NoFrame)
            scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroller.setWidget(panel)
            scroller.setMinimumWidth(240)
            body.addWidget(scroller, 1)
            layout.addLayout(body, 1)
            layout.addWidget(self.hint)
            self.view.point_requested.connect(self.add_pin)
            self.view.placement_cancelled.connect(lambda: self.add.setChecked(False))

        self.preferences.pins_changed.connect(self.refresh_markers)
        self.preferences.option_changed.connect(self.apply_map_option)
        self.view.marker_requested.connect(self.activate_marker)
        self.selector.currentIndexChanged.connect(self.switch_map)
        self.apply_map_option("map_id")
        self.update_cache_ui()

    def switch_map(self) -> None:
        if not self.preferences.set_option("map_id", self.selector.currentData()):
            self.apply_map_option("map_id")

    def apply_map_option(self, key: str) -> None:
        if key == "map_label_language":
            self.rebuild(preserve_view=True)
            return
        if key == "map_layers":
            self.apply_layers()
            return
        if key != "map_id":
            return
        map_id = self.preferences.options[key]
        if map_id not in MAPS:
            map_id = DEFAULT_MAP_ID
        with QSignalBlocker(self.selector):
            self.selector.setCurrentIndex(self.selector.findData(map_id))
        if self.map_id == map_id:
            return
        if self.overlay is not None:
            self.overlay.clear_layer()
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
        if self.preview_button is not None:
            self.preview_button.setEnabled(self.wiki)
            self.overlay_button.setEnabled(self.wiki)
        self.view.set_map_background(self.maps.pixmap if self.wiki else None)
        if self.wiki:
            self.view.set_bounds(WIKI_BOUNDS)
            self.draw_wiki_markers()
        else:
            self.view.set_bounds(MAP_BOUNDS)
            self.draw_place_markers()
        self.draw_pins()
        if not self.compact:
            self.rebuild_legend()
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
        data = {**self.maps.markers, **reference}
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
            source = reference_map_url(self.map_id) if group in reference else ""
            if source and group in REFERENCE_LAYERS and group != "Compounds":
                source += f"?layer={REFERENCE_LAYERS[group]}"
            for index, entry in enumerate(entries):
                if not isinstance(entry, list) or len(entry) < 2:
                    continue
                x, y = entry[0], entry[1]
                if group not in reference:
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

    def draw_pins(self) -> None:
        if not self.wiki and self.map_id != DEFAULT_MAP_ID:
            return
        visible = not self.wiki or "personal" in self.preferences.options["map_layers"]
        for pin in self.preferences.pins.values():
            if pin.map_id != self.map_id or not self.view.bounds.contains(pin.x, pin.y):
                continue
            key = ("pin", pin.id)
            item = self.draw_marker(key, pin.name, pin.x, pin.y, PIN_COLOR)
            item.setVisible(visible)
            self.meta[key] = {"name": pin.name, "group": "personal", "group_name": "个人标记"}

    def refresh_markers(self) -> None:
        scene = self.view.scene()
        for key in [key for key in self.markers if key[0] == "pin"]:
            item, _color = self.markers.pop(key)
            scene.removeItem(item)
            self.meta.pop(key, None)
        self.draw_pins()
        self.rebuild_legend()
        self.refresh_results()

    def draw_marker(self, key, name: str, x: float, y: float, color: QColor):
        scene = self.view.scene()
        tile = self.map_id == DEFAULT_MAP_ID and key[0] == "place"
        if tile:
            dot = scene.addRect(-101, -33, 202, 66)
            lines = name.splitlines()
            self.add_compound_label(dot, lines[0], 16, -25 if len(lines) > 1 else -12, color)
            if len(lines) > 1:
                self.add_compound_label(dot, lines[1], 11, 4, QColor("#c9b7a3"))
        else:
            dot = scene.addEllipse(-5, -5, 10, 10)
            dot.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        dot.setPos(x, y)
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
        font = QFont()
        font.setPixelSize(size)
        label.setFont(font)
        label.setText(QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, 184))
        label.setBrush(color)
        label.setPos(-label.boundingRect().width() / 2, y)

    def rebuild_legend(self) -> None:
        if self.legend is None or self.legend_title is None:
            return
        self.legend.setVisible(self.wiki)
        self.legend_title.setVisible(self.wiki)
        with QSignalBlocker(self.legend):
            scroll = self.legend.verticalScrollBar().value()
            events_expanded = self.event_legend is not None and self.event_legend.isExpanded()
            self.legend_rows.clear()
            self.event_legend = None
            self.event_disclosure = None
            self.legend.clear()
            if not self.wiki:
                return
            counts = Counter(data["group"] for data in self.meta.values())
            groups = [group for group in GROUP_ORDER if counts[group]]
            groups.extend(sorted(counts.keys() - GROUP_STYLES.keys() - {"personal"}))
            if counts["personal"]:
                groups.append("personal")
            for group in groups:
                count = counts[group]
                name, color, shape = group_style(group)
                if group == "personal":
                    name, color, shape = "个人标记", PIN_COLOR.name(), "circle"
                is_event = group in EVENT_GROUPS
                labels = [EVENT_GROUPS[group], str(count)] if is_event else [f"{name}  {count}"]
                row = QTreeWidgetItem(labels)
                row.setIcon(0, shape_icon(color, shape))
                row.setToolTip(0, f"{name} · {count} 个标记")
                row.setData(0, Qt.ItemDataRole.UserRole, group)
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                self.legend_rows[group] = row
                if is_event:
                    if self.event_legend is None:
                        total = sum(counts[event] for event in EVENT_GROUPS)
                        self.event_legend = QTreeWidgetItem([f"活动点  {total}"])
                        font = self.event_legend.font(0)
                        font.setBold(True)
                        self.event_legend.setFont(0, font)
                        self.event_legend.setFlags(self.event_legend.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        self.event_legend.setToolTip(0, "一次显示或隐藏所有活动点。")
                        self.legend.addTopLevelItem(self.event_legend)
                    row.setBackground(0, EVENT_ROW_BRUSH)
                    row.setBackground(1, EVENT_ROW_BRUSH)
                    row.setForeground(1, EVENT_COUNT_BRUSH)
                    row.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self.event_legend.addChild(row)
                else:
                    self.legend.addTopLevelItem(row)
                    row.setFirstColumnSpanned(True)
            if self.event_legend is not None:
                self.event_disclosure = QToolButton()
                self.event_disclosure.setObjectName("mapLegendDisclosure")
                self.event_disclosure.setCheckable(True)
                self.event_disclosure.setIconSize(QSize(16, 16))
                self.event_disclosure.clicked.connect(self.toggle_event_legend)
                self.legend.setItemWidget(self.event_legend, 1, self.event_disclosure)
                self.event_legend.setExpanded(events_expanded)
                self.update_event_disclosure(self.event_legend)
            self.sync_legend_checks(self.preferences.options["map_layers"])
            self.legend.verticalScrollBar().setValue(scroll)

    def toggle_event_legend(self) -> None:
        if self.event_legend is not None:
            self.event_legend.setExpanded(not self.event_legend.isExpanded())

    def update_event_disclosure(self, item: QTreeWidgetItem) -> None:
        if item is not self.event_legend or self.event_disclosure is None or self.legend is None:
            return
        expanded = item.isExpanded()
        action = "收起活动图层" if expanded else "展开活动图层"
        self.event_disclosure.setChecked(expanded)
        self.event_disclosure.setIcon(event_disclosure_icon(expanded))
        self.event_disclosure.setAccessibleName(action)
        self.event_disclosure.setToolTip(action)
        background = EVENT_HEADER_BRUSH if expanded else QBrush()
        with QSignalBlocker(self.legend):
            item.setBackground(0, background)
            item.setBackground(1, background)
        last_row = item.child(item.childCount() - 1) if expanded else item
        self.legend.scrollToItem(last_row)

    def sync_legend_checks(self, visible: list[str]) -> None:
        if self.legend is None:
            return
        with QSignalBlocker(self.legend):
            for group, item in self.legend_rows.items():
                item.setCheckState(0, Qt.CheckState.Checked if group in visible else Qt.CheckState.Unchecked)
            if self.event_legend is not None:
                states = {self.legend_rows[group].checkState(0) for group in EVENT_GROUPS if group in self.legend_rows}
                state = states.pop() if len(states) == 1 else Qt.CheckState.PartiallyChecked
                self.event_legend.setCheckState(0, state)

    def toggle_legend(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        if item is self.event_legend:
            groups = [group for group in EVENT_GROUPS if group in self.legend_rows]
        else:
            group = item.data(0, Qt.ItemDataRole.UserRole)
            if not isinstance(group, str):
                return
            groups = [group]
        visible = set(self.preferences.options["map_layers"])
        if item.checkState(0) == Qt.CheckState.Checked:
            visible.update(groups)
        else:
            visible.difference_update(groups)
        if not self.preferences.set_option("map_layers", sorted(visible)):
            self.apply_layers()

    def apply_layers(self) -> None:
        if not self.wiki:
            return
        visible = self.preferences.options["map_layers"]
        for key, (marker, _color) in self.markers.items():
            marker.setVisible(self.meta[key]["group"] in visible)
        self.sync_legend_checks(visible)
        self.refresh_results()

    def request_cache(self) -> None:
        if self.maps is not None:
            self.maps.request()

    def open_map_preview(self) -> None:
        if not self.wiki or self.maps is None or self.maps.pixmap is None:
            return
        if self.overlay is not None:
            self.overlay.hide()
        markers, landmarks = [], []
        for key, (item, color) in self.markers.items():
            if item.isVisible():
                markers.append(self.copy_map_marker(key, item, color))
            if self.meta[key]["group"] == "Compounds":
                landmarks.append(self.copy_map_marker(key, item, color))
        dialog = MapPreview(MAPS[self.map_id][0], self.maps.pixmap, WIKI_BOUNDS, markers, landmarks, self)
        dialog.exec()
        if dialog.overlay_layer is not None:
            self.get_overlay().set_layer(*dialog.overlay_layer)
        dialog.deleteLater()

    def copy_map_marker(self, key, item, color) -> MarkerItem:
        if isinstance(item, MarkerItem):
            shape, size, label, z = item.shape_name, item.size, item.label, item.base_z
        else:
            shape, size, label, z = "circle", 10, self.meta[key]["name"], 5
        marker = MarkerItem(color.name(), shape, size, label, z)
        marker.setPos(item.pos())
        return marker

    def refresh_overlay(self) -> None:
        if self.overlay is None:
            return
        if not self.wiki:
            self.overlay.clear_layer()
            return
        markers = (self.copy_map_marker(key, item, color)
                   for key, (item, color) in self.markers.items() if item.isVisible())
        self.overlay.set_live_markers(markers, WIKI_BOUNDS)

    def open_map_overlay(self) -> None:
        if not self.wiki:
            return
        overlay = self.get_overlay()
        if overlay.map_bounds is not None:
            overlay.edit()
            return
        self.refresh_overlay()
        screen = self.screen().geometry()
        side = round(min(screen.width(), screen.height()) * 0.68)
        geometry = QRect(0, 0, side, side)
        geometry.moveCenter(screen.center())
        overlay.start_alignment(geometry)

    def get_overlay(self) -> MapOverlay:
        if self.overlay is None:
            self.overlay = MapOverlay()
            self.overlay.set_shortcut_label(self.overlay_shortcut)
        return self.overlay

    def set_overlay_shortcut(self, label: str) -> None:
        self.overlay_shortcut = label
        if self.overlay is not None:
            self.overlay.set_shortcut_label(label)

    def toggle_map_overlay(self) -> bool:
        if not self.wiki:
            return False
        if self.overlay is not None and self.overlay.has_layer():
            self.overlay.toggle_visibility()
        else:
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
        if self.cache_button is None:
            return
        available = self.maps is not None
        self.cache_button.setVisible(available)
        if not available:
            self.cache_status.hide()
            self.cache_details.hide()
            self.cache_feedback.hide()
            return
        loaded = self.maps.loaded
        pending = self.maps.pending
        self.cache_button.setEnabled(not pending)
        self.cache_button.setText(
            "缓存中…" if pending else ("更新 Wiki 地图" if loaded else "缓存 Wiki 地图")
        )
        self.cache_status.setVisible(available and loaded)
        if available and loaded:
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

    def activate_marker(self, key: tuple) -> None:
        entry = self.markers.get(key)
        if entry is None or not entry[0].isVisible():
            return
        if not self.compact or key[0] == "pin":
            self.selected_key = key
            if self.compact:
                for index in range(self.results.count()):
                    result = self.results.item(index)
                    if self.item_key(result) == key:
                        with QSignalBlocker(self.results):
                            self.results.setCurrentItem(result)
                        break
            self.update_selection()
        self.view.locate(entry[0].pos())

    def activate_suggestion(self, index: QModelIndex) -> None:
        if index.isValid():
            kind, entry_id = index.data(Qt.ItemDataRole.UserRole)
            self.activate_marker((kind, entry_id))

    def select_pin_result(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            self.activate_marker(self.item_key(item))
        else:
            self.selected_key = None
            self.update_selection()

    @staticmethod
    def item_key(item: QListWidgetItem):
        kind, entry_id = item.data(Qt.ItemDataRole.UserRole)
        return kind, entry_id

    def refresh_results(self) -> None:
        entry = self.markers.get(self.selected_key)
        if entry is None or not entry[0].isVisible():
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
                if key[0] != "pin" or not item.isVisible():
                    continue
                result = QListWidgetItem(self.meta[key]["name"])
                result.setForeground(color)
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
            result.setForeground(color)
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
            selected = marker_key == key
            if isinstance(marker, MarkerItem):
                marker.set_selected(selected)
            elif self.map_id == DEFAULT_MAP_ID and marker_key[0] == "place":
                marker.setPen(QPen(QColor("#c4926e" if selected else "#4b5148"), 2 if selected else 1))
                marker.setBrush(QColor("#474036" if selected else "#2c3732"))
                marker.setZValue(1 if selected else 0)
            else:
                marker.setPen(QPen(QColor("#ffffff") if selected else QColor("#1c2521"), 2 if selected else 1.5))
                marker.setZValue(3 if selected else 2)
                marker.setBrush(color)
        if not self.compact:
            editing_pin = self.selected_pin() is not None
            self.rename.setEnabled(editing_pin)
            self.remove.setEnabled(editing_pin)
            data = self.meta.get(key, {}) if key else {}
            fields = ("group_name", "english", "note") if data.get("group") in EVENT_GROUPS else ("chinese", "english", "note")
            parts = [str(data.get(field) or "") for field in fields]
            details = "\n".join(part for part in parts if part)
            if not details and data:
                details = str(data.get("group_name") or "")
            self.place_details.setText(details)
            self.place_details.setVisible(bool(details))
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
        self.wiki_link.setText(f'<a style="color:#eab991" href="{url}">{text}</a>')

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
            self.hint.setText("拖动平移，滚轮缩放。")
        elif self.map_id == DEFAULT_MAP_ID:
            if self.maps is not None:
                self.hint.setText(
                    "当前为原创示意图。点击「缓存 Wiki 地图」可显示 Wiki 底图与全部标记。"
                )
            else:
                self.hint.setText("据点按英文名排列，图上位置与游戏方位无关。拖动平移，滚轮缩放。")
        else:
            self.hint.setText("点击「缓存 Wiki 地图」下载底图，缓存后可离线查看。")

    def toggle_placement(self, enabled: bool) -> None:
        self.view.set_placement(enabled)
        self.add.setText("取消添加" if enabled else "添加标记")
        self.update_hint()

    def add_pin(self, point: QPointF) -> None:
        self.add.setChecked(False)
        name = self.ask_name("添加标记")
        if name:
            self.search.clear()
            self.preferences.add_pin(name, point.x(), point.y(), self.map_id, reveal=self.wiki)

    def selected_pin(self) -> MapPin | None:
        if self.selected_key is None:
            return None
        kind, entry_id = self.selected_key
        return self.preferences.pins.get(entry_id) if kind == "pin" else None

    def ask_name(self, title: str, default: str = "") -> str:
        name, accepted = QInputDialog.getText(self, title, "标记名称", text=default)
        return name.strip()[:48] if accepted else ""

    def rename_pin(self) -> None:
        pin = self.selected_pin()
        if pin is not None:
            name = self.ask_name("重命名标记", pin.name)
            if name and name != pin.name:
                if not self.compact:
                    self.search.clear()
                self.preferences.rename_pin(pin.id, name)

    def remove_pin(self) -> None:
        pin = self.selected_pin()
        if pin is not None:
            answer = QMessageBox.question(
                self, "删除标记", f"删除「{pin.name}」？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.preferences.remove_pin(pin.id)
