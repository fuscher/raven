from PySide6.QtCore import QPoint, QPointF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsItem,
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
    QVBoxLayout,
    QWidget,
)

from .library import DEFAULT_MAP_ID, LEGACY_MAP_ID, MapPin, Preferences, search_key
from .map_art import MAP_BOUNDS, draw_terrain
from .map_places import ASHWATER, STILLWATER, STILLWATER_WIKI

MAPS = {
    DEFAULT_MAP_ID: ("静水河湾", STILLWATER),
    LEGACY_MAP_ID: ("灰湾湿地", ASHWATER),
}
PLACE_COLOR = QColor("#e4dfc7")
PIN_COLOR = QColor("#efa77b")


class MapView(QGraphicsView):
    point_requested = Signal(QPointF)
    placement_cancelled = Signal()
    marker_requested = Signal(tuple)

    def __init__(self):
        super().__init__()
        self.setObjectName("mapView")
        self.setAccessibleName("互动地图")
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

    def overview(self) -> None:
        self.in_overview = True
        self.resetTransform()
        self.fitInView(MAP_BOUNDS, Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.in_overview:
            self.overview()

    def zoom(self, factor: float, anchor: QPoint | None = None) -> None:
        minimum = min(
            (self.viewport().width() - 4) / MAP_BOUNDS.width(),
            (self.viewport().height() - 4) / MAP_BOUNDS.height(),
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
                if MAP_BOUNDS.contains(point):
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
    def __init__(self, preferences: Preferences, compact: bool):
        super().__init__()
        self.preferences = preferences
        self.compact = compact
        self.view = MapView()
        self.markers = {}
        self.places = {}
        self.map_id = ""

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

        if compact:
            layout.addWidget(self.view, 1)
            layout.addWidget(self.hint)
            layout.addWidget(self.results)
        else:
            body = QHBoxLayout()
            body.setSpacing(10)
            body.addWidget(self.view, 3)
            sidebar = QVBoxLayout()
            self.search = QLineEdit()
            self.search.setPlaceholderText("搜索地点或标记")
            self.search.setAccessibleName("搜索地点或标记")
            self.search.setClearButtonEnabled(True)
            self.search.textChanged.connect(self.refresh_results)
            self.search.returnPressed.connect(self.locate_first_result)
            sidebar.addWidget(self.search)
            sidebar.addWidget(self.results, 1)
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
            self.wiki_link = QLabel(
                f'<a style="color:#eab991" href="{STILLWATER_WIKI}#Interactive_Map">打开 Wiki 互动地图 ↗</a>'
            )
            self.wiki_link.setOpenExternalLinks(True)
            sidebar.addWidget(self.wiki_link)
            body.addLayout(sidebar, 1)
            layout.addLayout(body, 1)
            layout.addWidget(self.hint)
            self.view.point_requested.connect(self.add_pin)
            self.view.placement_cancelled.connect(lambda: self.add.setChecked(False))

        self.preferences.pins_changed.connect(self.refresh_markers)
        self.preferences.option_changed.connect(self.apply_map_option)
        self.view.marker_requested.connect(self.activate_marker)
        self.selector.currentIndexChanged.connect(self.switch_map)
        self.apply_map_option("map_id")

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
        name, places = MAPS[map_id]
        self.places = {place.id: place for place in places}
        self.view.setAccessibleName(f"{name}互动示意")
        self.view.scene().clear()
        self.markers.clear()
        if map_id == LEGACY_MAP_ID:
            draw_terrain(self.view.scene())
        if not self.compact:
            self.add.setChecked(False)
            with QSignalBlocker(self.search):
                self.search.clear()
            self.wiki_link.setVisible(map_id == DEFAULT_MAP_ID)
        self.refresh_markers()
        self.view.overview()

    def refresh_markers(self) -> None:
        scene = self.view.scene()
        for item, _color in self.markers.values():
            scene.removeItem(item)
        self.markers.clear()
        for place in self.places.values():
            self.draw_marker(("place", place.id), place.name, place.x, place.y, PLACE_COLOR)
        for pin in self.preferences.pins.values():
            if pin.map_id == self.map_id and MAP_BOUNDS.contains(pin.x, pin.y):
                self.draw_marker(("pin", pin.id), pin.name, pin.x, pin.y, PIN_COLOR)
        self.refresh_results()

    def draw_marker(self, key, name: str, x: float, y: float, color: QColor) -> None:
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
        # Keep the full pin name in the list and tooltip; reserve canvas labels for named places.
        if not tile and not self.compact and key[0] == "place":
            label = QGraphicsSimpleTextItem(name, dot)
            label.setBrush(color)
            label.setPos(7, -9)
        self.markers[key] = (dot, color)

    @staticmethod
    def add_compound_label(tile, text, size, y, color):
        label = QGraphicsSimpleTextItem(tile)
        font = QFont()
        font.setPixelSize(size)
        label.setFont(font)
        label.setText(QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, 184))
        label.setBrush(color)
        label.setPos(-label.boundingRect().width() / 2, y)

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
            kind, _entry_id = key
            if self.compact and kind == "place":
                continue
            place = self.places.get(key[1]) if kind == "place" else None
            name = place.name if place else item.toolTip()
            if query not in search_key(item.toolTip()):
                continue
            result = QListWidgetItem(name)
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
            if self.map_id == DEFAULT_MAP_ID and marker_key[0] == "place":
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
            place = self.places.get(key[1]) if key and key[0] == "place" else None
            self.place_details.setText(f"{place.english_name}\n{place.summary}" if place else "")
            self.place_details.setVisible(bool(place and place.summary))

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
        elif self.map_id == DEFAULT_MAP_ID:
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
