from urllib.parse import quote

from PySide6.QtCore import QPoint, QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .library import DEFAULT_MAP_ID, LEGACY_MAP_ID, MapPin, Preferences, search_key
from .map_art import MAP_BOUNDS, draw_terrain
from .map_places import ASHWATER, STILLWATER, STILLWATER_WIKI
from .wiki_map import GROUP_STYLES, WIKI_BOUNDS, WikiMapCache, group_style

MAPS = {
    DEFAULT_MAP_ID: ("静水河湾", STILLWATER),
    LEGACY_MAP_ID: ("灰湾湿地", ASHWATER),
}
PLACE_COLOR = QColor("#e4dfc7")
PIN_COLOR = QColor("#efa77b")
WIKI_BASE = "https://huntshowdown.wiki.gg/wiki/"
GROUP_ORDER = list(GROUP_STYLES)
GROUP_SIZES = {
    "Compounds": 15,
    "Boss_Lairs": 11,
    "Rotjaw_Spawns": 10,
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


class MarkerItem(QGraphicsItem):
    """A map marker drawn by RAVEN; it keeps its screen size while zooming."""

    def __init__(self, color: str, shape: str, size: float, label: str = "", z: float = 2):
        super().__init__()
        self.color = QColor(color)
        self.shape = shape
        self.size = float(size)
        self.label = label
        self.selected = False
        self.base_z = z
        self.font = QFont()
        self.font.setPixelSize(11)
        self.font.setBold(True)
        self.text_width = QFontMetrics(self.font).horizontalAdvance(label) if label else 0
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(z)
        half = self.size / 2
        bounds = QRectF(-half - 5, -half - 5, self.size + 10, self.size + 10)
        if label:
            bounds = bounds.united(QRectF(half + 7, -10, self.text_width + 4, 20))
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
        if self.shape == "pin":
            painter.drawEllipse(QPointF(0, -half * 0.18), half, half)
            painter.drawPolygon(QPolygonF([
                QPointF(0, half * 0.98),
                QPointF(-half * 0.6, half * 0.2),
                QPointF(half * 0.6, half * 0.2),
            ]))
        else:
            painter.drawPath(shape_path(self.shape, self.size))
        if self.label:
            path = QPainterPath()
            path.addText(half + 7, 4, self.font, self.label)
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
        self.maps = maps
        self.view = MapView()
        self.markers = {}
        self.meta = {}
        self.places = {}
        self.hidden_groups: set[str] = set()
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

        self.results = QListWidget()
        self.results.setAccessibleName("个人标记" if compact else "地图搜索结果")
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.currentItemChanged.connect(self.locate_result)
        self.results.itemActivated.connect(self.locate_result)
        self.hint = QLabel()
        self.hint.setObjectName("subtitle")
        self.hint.setWordWrap(True)

        self.cache_button: QPushButton | None = None
        self.cache_status: QLabel | None = None
        self.legend: QListWidget | None = None
        self.legend_title: QLabel | None = None
        self.cache_message = ""

        if compact:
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
            if maps is not None:
                self.cache_button = QPushButton("缓存 Wiki 地图")
                self.cache_button.setAccessibleName("缓存 Wiki 互动地图数据")
                self.cache_button.setToolTip(
                    "以你的操作为准，从 huntshowdown.wiki.gg 下载静水河湾底图与标记，"
                    "保存在本机配置目录，供离线查看。"
                )
                self.cache_button.clicked.connect(self.request_cache)
                self.cache_status = QLabel()
                self.cache_status.setObjectName("subtitle")
                self.cache_status.setWordWrap(True)
                sidebar.addWidget(self.cache_button)
                sidebar.addWidget(self.cache_status)
            self.search = QLineEdit()
            self.search.setPlaceholderText("搜索地点或标记")
            self.search.setAccessibleName("搜索地点或标记")
            self.search.setClearButtonEnabled(True)
            self.search.textChanged.connect(self.refresh_results)
            self.search.returnPressed.connect(self.locate_first_result)
            sidebar.addWidget(self.search)
            sidebar.addWidget(self.results, 2)
            self.legend_title = QLabel("图层")
            self.legend_title.setObjectName("subtitle")
            sidebar.addWidget(self.legend_title)
            self.legend = QListWidget()
            self.legend.setAccessibleName("地图图层")
            self.legend.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.legend.setMinimumHeight(96)
            self.legend.itemChanged.connect(self.toggle_legend)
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
        if maps is not None:
            maps.changed.connect(self.cache_changed)
            maps.failed.connect(self.cache_failed)
            maps.progress.connect(self.cache_progress)
        self.apply_map_option("map_id")
        self.update_cache_ui()

    def switch_map(self) -> None:
        if not self.preferences.set_option("map_id", self.selector.currentData()):
            self.apply_map_option("map_id")

    def apply_map_option(self, key: str) -> None:
        if key != "map_id":
            return
        map_id = self.preferences.options[key]
        if map_id not in MAPS:
            map_id = DEFAULT_MAP_ID
        with QSignalBlocker(self.selector):
            self.selector.setCurrentIndex(self.selector.findData(map_id))
        if self.map_id == map_id:
            return
        self.map_id = map_id
        self.places = {place.id: place for place in MAPS[map_id][1]}
        if not self.compact:
            self.view.setAccessibleName(f"{MAPS[map_id][0]}互动地图")
            self.add.setChecked(False)
            with QSignalBlocker(self.search):
                self.search.clear()
        self.rebuild()

    def rebuild(self) -> None:
        scene = self.view.scene()
        scene.clear()
        self.markers.clear()
        self.meta.clear()
        self.wiki = self.map_id == DEFAULT_MAP_ID and self.maps is not None and self.maps.loaded
        if self.wiki:
            self.view.set_bounds(WIKI_BOUNDS)
            self.draw_background()
            self.draw_wiki_markers()
        else:
            self.view.set_bounds(MAP_BOUNDS)
            if self.map_id == LEGACY_MAP_ID:
                draw_terrain(scene)
            self.draw_place_markers()
        self.draw_pins()
        if not self.compact:
            self.rebuild_legend()
            self.view.setAccessibleName(
                f"静水河湾{' Wiki 互动地图' if self.wiki else '互动示意'}"
                if self.map_id == DEFAULT_MAP_ID else "灰湾湿地互动示意"
            )
        self.refresh_results()
        self.view.overview()
        self.update_cache_ui()

    def draw_background(self) -> None:
        if self.maps is None or self.maps.pixmap is None:
            return
        image = self.maps.pixmap
        if image.isNull() or image.width() <= 0:
            return
        item = QGraphicsPixmapItem(image)
        item.setScale(WIKI_BOUNDS.width() / image.width())
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setZValue(-10)
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.view.scene().addItem(item)

    def draw_wiki_markers(self) -> None:
        if self.maps is None:
            return
        data = self.maps.markers
        groups = [group for group in GROUP_ORDER if group in data]
        groups += sorted(group for group in data if group not in GROUP_ORDER)
        scene = self.view.scene()
        for group in groups:
            entries = data.get(group)
            if not isinstance(entries, list):
                continue
            group_name, color, shape = group_style(group)
            size = GROUP_SIZES.get(group, 7)
            for index, entry in enumerate(entries):
                if not isinstance(entry, list) or len(entry) < 2:
                    continue
                x, y = entry[0], entry[1]
                props = entry[2] if len(entry) > 2 and isinstance(entry[2], dict) else {}
                english = str(props.get("label") or "")
                note = str(props.get("desc") or "")
                place = self.compounds.get(search_key(english)) if group == "Compounds" else None
                if place is not None:
                    name = place.name
                    note = place.summary or note
                elif english:
                    name = english
                else:
                    name = f"{group_name} {index + 1}"
                if self.compact and group != "Compounds":
                    continue
                label = name if group == "Compounds" and not self.compact else ""
                key = ("wiki", f"{group}:{index}")
                item = MarkerItem(color, shape, size, label=label, z=3 if group == "Compounds" else 2)
                item.setPos(x, y)
                tip = "\n".join(part for part in (english, note) if part) or name
                item.setToolTip(tip)
                item.setData(0, key)
                item.setVisible(group not in self.hidden_groups)
                scene.addItem(item)
                self.markers[key] = (item, QColor(color))
                self.meta[key] = {
                    "name": name,
                    "english": english,
                    "note": note,
                    "group": group,
                    "group_name": group_name,
                    "article": str(props.get("article") or ""),
                    "place": place,
                }

    def draw_place_markers(self) -> None:
        for place in self.places.values():
            key = ("place", place.id)
            self.draw_marker(key, place.name, place.x, place.y, PLACE_COLOR)
            self.meta[key] = {
                "name": place.name,
                "english": place.english_name,
                "note": place.summary,
                "group": "",
                "group_name": "",
                "article": "",
                "place": place,
            }

    def draw_pins(self) -> None:
        for pin in self.preferences.pins.values():
            if pin.map_id == self.map_id and self.view.bounds.contains(pin.x, pin.y):
                key = ("pin", pin.id)
                self.draw_marker(key, pin.name, pin.x, pin.y, PIN_COLOR)
                self.meta[key] = {
                    "name": pin.name,
                    "english": "",
                    "note": "",
                    "group": "pins",
                    "group_name": "个人标记",
                    "article": "",
                    "place": None,
                }

    def refresh_markers(self) -> None:
        scene = self.view.scene()
        for key in [key for key in self.markers if key[0] == "pin"]:
            item, _color = self.markers.pop(key)
            scene.removeItem(item)
            self.meta.pop(key, None)
        self.draw_pins()
        self.refresh_results()

    def draw_marker(self, key, name: str, x: float, y: float, color: QColor):
        scene = self.view.scene()
        tile = self.map_id == DEFAULT_MAP_ID and key[0] == "place"
        if tile:
            dot = scene.addRect(-101, -33, 202, 66)
            self.add_compound_label(dot, name, 16, -25, color)
            self.add_compound_label(dot, self.places[key[1]].english_name, 11, 4, QColor("#c9b7a3"))
        else:
            dot = scene.addEllipse(-5, -5, 10, 10)
            dot.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        dot.setPos(x, y)
        tip = f"{name}\n{self.places[key[1]].english_name}" if tile else name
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
        self.legend.blockSignals(True)
        self.legend.clear()
        if self.wiki and self.maps is not None:
            data = self.maps.markers
            groups = [group for group in GROUP_ORDER if group in data]
            groups += sorted(group for group in data if group not in GROUP_ORDER)
            for group in groups:
                entries = data.get(group)
                if not isinstance(entries, list) or not entries:
                    continue
                name, color, shape = group_style(group)
                row = QListWidgetItem(f"{name}  {len(entries)}")
                row.setIcon(shape_icon(color, shape))
                row.setToolTip(f"{name} · {len(entries)} 个标记")
                row.setData(Qt.ItemDataRole.UserRole, group)
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(
                    Qt.CheckState.Unchecked if group in self.hidden_groups else Qt.CheckState.Checked
                )
                self.legend.addItem(row)
        self.legend.setVisible(self.wiki)
        self.legend_title.setVisible(self.wiki)
        self.legend.blockSignals(False)

    def toggle_legend(self, item: QListWidgetItem) -> None:
        group = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(group, str):
            return
        if item.checkState() == Qt.CheckState.Checked:
            self.hidden_groups.discard(group)
        else:
            self.hidden_groups.add(group)
        visible = group not in self.hidden_groups
        for key, (marker, _color) in self.markers.items():
            if self.meta.get(key, {}).get("group") == group:
                marker.setVisible(visible)
        self.refresh_results()

    def request_cache(self) -> None:
        if self.maps is None or self.maps.pending:
            return
        self.cache_message = "正在读取 Wiki 地图页面…"
        self.update_cache_ui()
        self.maps.request()

    def cache_changed(self) -> None:
        self.cache_message = ""
        if self.map_id == DEFAULT_MAP_ID:
            self.rebuild()
        else:
            self.update_cache_ui()

    def cache_failed(self, message: str) -> None:
        self.cache_message = ""
        self.update_cache_ui()

    def cache_progress(self, message: str) -> None:
        self.cache_message = message
        self.update_cache_ui()

    def update_cache_ui(self) -> None:
        if self.cache_button is None or self.cache_status is None or self.maps is None:
            return
        pending = self.maps.pending
        self.cache_button.setEnabled(not pending)
        self.cache_button.setText(
            "缓存中…" if pending else ("更新 Wiki 地图" if self.maps.loaded else "缓存 Wiki 地图")
        )
        if pending:
            text = self.cache_message or "正在读取 Wiki 数据…"
        elif self.maps.error:
            text = f"缓存失败：{self.maps.error[:160]}"
        elif self.maps.loaded:
            revision = self.maps.revision
            fetched = str((self.maps.data or {}).get("fetched") or "")[:10]
            text = f"已缓存本机 · Wiki 修订 {revision}"
            if fetched:
                text += f" · {fetched}"
            text += "\n标记数据来自 Hunt: Showdown Wiki（CC BY-SA 4.0）；底图版权归 Crytek 所有。"
        else:
            text = "底图与标记不随程序分发，仅在你点击后从 wiki.gg 下载到本机。"
        self.cache_status.setText(text)

    def activate_marker(self, key: tuple) -> None:
        for index in range(self.results.count()):
            result = self.results.item(index)
            if self.item_key(result) == key:
                if self.results.currentItem() is result:
                    self.locate_result(result)
                else:
                    self.results.setCurrentItem(result)
                return
        if not self.compact and self.search.text():
            self.search.clear()
            self.activate_marker(key)
        elif key in self.markers:
            self.view.locate(self.markers[key][0].pos())

    @staticmethod
    def item_key(item: QListWidgetItem):
        kind, entry_id = item.data(Qt.ItemDataRole.UserRole)
        return kind, entry_id

    def refresh_results(self) -> None:
        current = self.results.currentItem()
        previous_key = self.item_key(current) if current else None
        self.results.blockSignals(True)
        self.results.clear()
        query = "" if self.compact else search_key(self.search.text())
        for key, (item, color) in self.markers.items():
            if self.compact and key[0] != "pin":
                continue
            if not item.isVisible():
                continue
            data = self.meta.get(key, {})
            haystack = search_key(" ".join(
                str(data.get(field) or "")
                for field in ("name", "english", "note", "group_name")
            ))
            if query not in haystack:
                continue
            result = QListWidgetItem(str(data.get("name") or item.toolTip()))
            result.setForeground(color)
            result.setToolTip(item.toolTip())
            result.setData(Qt.ItemDataRole.UserRole, key)
            self.results.addItem(result)
            if key == previous_key:
                self.results.setCurrentItem(result)
        self.results.blockSignals(False)
        self.update_selection()
        self.update_hint()

    def locate_first_result(self) -> None:
        item = self.results.item(0)
        if item is not None:
            if self.results.currentItem() == item:
                self.locate_result(item)
            else:
                self.results.setCurrentItem(item)

    def locate_result(self, item: QListWidgetItem | None) -> None:
        self.update_selection()
        if item is not None:
            marker, _color = self.markers[self.item_key(item)]
            self.view.locate(marker.pos())

    def update_selection(self) -> None:
        current = self.results.currentItem()
        key = self.item_key(current) if current else None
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
            parts = [str(data.get(field) or "") for field in ("english", "note")]
            details = "\n".join(part for part in parts if part)
            if not details and data:
                details = str(data.get("group_name") or "")
            self.place_details.setText(details)
            self.place_details.setVisible(bool(details))
            self.update_wiki_link(data)

    def update_wiki_link(self, data: dict) -> None:
        if self.map_id != DEFAULT_MAP_ID:
            self.wiki_link.setVisible(False)
            return
        self.wiki_link.setVisible(True)
        article = str(data.get("article") or "")
        if article:
            url = WIKI_BASE + quote(article.replace(" ", "_"), safe="/")
            text = "查看选中标记的 Wiki 条目 ↗"
        else:
            url = f"{STILLWATER_WIKI}#Interactive_Map"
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
        elif self.results.count() == 0:
            self.hint.setText("未找到匹配地点或标记。")
        elif self.wiki:
            self.hint.setText(
                "底图与标记来自 Hunt: Showdown Wiki，仅供个人离线查阅。拖动平移，滚轮缩放。"
            )
        elif self.map_id == DEFAULT_MAP_ID:
            if self.maps is not None:
                self.hint.setText(
                    "当前为原创示意图。点击「缓存 Wiki 地图」可显示 Wiki 底图与全部标记。"
                )
            else:
                self.hint.setText("据点按英文名排列，图上位置与游戏方位无关。拖动平移，滚轮缩放。")
        else:
            self.hint.setText("原创示意地图 · 拖动平移，滚轮缩放 · 浅色为地点，铜色为个人标记")

    def toggle_placement(self, enabled: bool) -> None:
        self.view.set_placement(enabled)
        self.add.setText("取消添加" if enabled else "添加标记")
        self.update_hint()

    def add_pin(self, point: QPointF) -> None:
        self.add.setChecked(False)
        name = self.ask_name("添加标记")
        if name:
            if not self.compact:
                self.search.clear()
            self.preferences.add_pin(name, point.x(), point.y(), self.map_id)

    def selected_pin(self) -> MapPin | None:
        item = self.results.currentItem()
        if item is None:
            return None
        kind, entry_id = self.item_key(item)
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
