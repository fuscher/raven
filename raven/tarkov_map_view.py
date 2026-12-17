import json
import math
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QComboBox, QWidget

from . import ASSETS_DIR
from .theme import PALETTES


@dataclass(frozen=True)
class InterchangeMap:
    key: str
    label: str
    filename: str


INTERCHANGE_MAPS = (
    InterchangeMap("outdoor", "室外", "interchange-outdoor-preview.svg"),
    InterchangeMap("1f", "1F", "interchange-1f.svg"),
    InterchangeMap("2f", "2F", "interchange-2f.svg"),
    InterchangeMap("3f", "3F", "interchange-3f.svg"),
)


@dataclass(frozen=True)
class MapMarker:
    layer: str
    label: str
    x: float
    y: float
    kind: str = ""
    id: str = ""


MARKER_LAYERS = (
    ("extracts", "撤离点", "#4fd8c6"),
    ("transits", "转移点", "#e0786b"),
)

MARKER_COLORS = {
    "pmc": "#4fd8c6",
    "scav": "#e2ad71",
    "shared": "#4fb3d8",
    "transit": "#e0786b",
}

MARKER_KIND_LABELS = {
    "pmc": "PMC撤离点",
    "scav": "Scav撤离点",
    "shared": "合作撤离点",
    "transit": "转移点",
}

KINDS_BY_LAYER = {
    "extracts": ("pmc", "scav", "shared"),
    "transits": ("transit",),
}

DEFAULT_KIND_BY_LAYER = {
    "extracts": "pmc",
    "transits": "transit",
}

MARKER_STORE_VERSION = 2

INITIAL_MARKERS = (
    MapMarker("extracts", "铁路撤离点", 91.43923865300147, 51.278184480234266, "pmc",
              "outdoor-extract-railway"),
    MapMarker("extracts", "发电站撤离点", 802.4275256222548, 100.14494875549046, "pmc",
              "outdoor-extract-power"),
    MapMarker("extracts", "安全屋撤离点", 560, 220, "pmc",
              "outdoor-extract-safehouse"),
    MapMarker("extracts", "Scav营地（合作撤离点）", 520, 340, "shared",
              "outdoor-extract-scav-camp"),
    MapMarker("extracts", "Emercom检查站", 795.9560761347, 693.7862371888726, "shared",
              "outdoor-extract-emercom"),
    MapMarker("extracts", "河畔之路（信号弹）", 45.63689604685211, 510.87554904831626, "scav",
              "outdoor-extract-riverside"),
    MapMarker("transits", "前往海关", 300, 35, "transit",
              "outdoor-transit-customs"),
    MapMarker("transits", "前往储备站", 280, 820, "transit",
              "outdoor-transit-reserve"),
)

MARKERS_BY_FLOOR = {
    "outdoor": INITIAL_MARKERS,
    "1f": (),
    "2f": (),
    "3f": (),
}


def marker_count(layer: str) -> int:
    return sum(1 for marker in INITIAL_MARKERS if marker.layer == layer)


def layer_label(layer: str) -> str:
    for key, label, _ in MARKER_LAYERS:
        if key == layer:
            return label
    return layer


def kind_label(kind: str) -> str:
    return MARKER_KIND_LABELS.get(kind, kind or "未分类")


def _is_number(value) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value))


def interchange_map_dir() -> Path:
    candidates = (
        ASSETS_DIR.parent.parent / "assets" / "tarkov" / "maps" / "interchange",
        ASSETS_DIR / "tarkov" / "maps" / "interchange",
        Path.cwd() / "assets" / "tarkov" / "maps" / "interchange",
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


class FloorSelector(QComboBox):
    """楼层选择器；滚轮不换层，交给地图做缩放。"""

    def wheelEvent(self, event):
        event.ignore()


class TarkovMapView(QWidget):
    """立交桥 SVG 地图预览：楼层切换、滚轮缩放、左键拖拽平移。"""

    floor_changed = Signal(str)
    zoom_changed = Signal(float)
    layer_visibility_changed = Signal(str, bool)
    calibration_changed = Signal(bool)
    markers_changed = Signal()

    MAX_ZOOM = 5.0
    VIEW_PADDING = 12.0

    def __init__(self, marker_store: Path | None = None, parent=None):
        super().__init__(parent)
        self.marker_store = marker_store
        self.setObjectName("tarkovMapCanvas")
        self.setAccessibleName("地图画布")
        self.setMinimumSize(240, 200)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self._palette = PALETTES["copper"]
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._dragging = False
        self._drag_origin = QPointF()
        self._drag_pan = QPointF()
        self._dragging_marker: MapMarker | None = None
        self._marker_drag_offset = QPointF()
        self.calibration_active = False
        self._calibration_snapshot: list[MapMarker] = []
        self.current_floor = "outdoor"
        self.layer_visibility = {key: True for key, _, _ in MARKER_LAYERS}
        self.markers_by_floor = {
            key: list(value) for key, value in MARKERS_BY_FLOOR.items()
        }

        folder = interchange_map_dir()
        self.renderers: dict[str, QSvgRenderer | None] = {}
        for entry in INTERCHANGE_MAPS:
            renderer = QSvgRenderer(str(folder / entry.filename))
            self.renderers[entry.key] = renderer if renderer.isValid() else None

        self.floor_selector = FloorSelector(self)
        self.floor_selector.setAccessibleName("切换地图")
        self.floor_selector.setToolTip("切换地图")
        for entry in INTERCHANGE_MAPS:
            self.floor_selector.addItem(entry.label, entry.key)
        self.floor_selector.setCurrentIndex(0)
        self.floor_selector.setFixedSize(112, 30)
        self.floor_selector.move(14, 14)
        self.floor_selector.currentIndexChanged.connect(self._on_selector_changed)
        self._load_markers()

    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def pan(self) -> QPointF:
        return QPointF(self._pan)

    @property
    def current_renderer(self) -> QSvgRenderer | None:
        return self.renderers.get(self.current_floor)

    def set_theme(self, palette) -> None:
        self._palette = palette
        self.update()

    def set_layer_visible(self, layer: str, visible: bool) -> None:
        if layer not in self.layer_visibility:
            return
        visible = bool(visible)
        if self.layer_visibility[layer] == visible:
            return
        self.layer_visibility[layer] = visible
        self.update()
        self.layer_visibility_changed.emit(layer, visible)

    def visible_markers(self) -> tuple[MapMarker, ...]:
        markers = self.markers_by_floor.get(self.current_floor, ())
        return tuple(marker for marker in markers if self.layer_visibility.get(marker.layer, True))

    def marker_position(self, label: str) -> tuple[float, float] | None:
        for marker in self.markers_by_floor.get(self.current_floor, ()):
            if marker.label == label:
                return marker.x, marker.y
        return None

    def markers_for_floor(self, floor_key: str | None = None) -> tuple[MapMarker, ...]:
        key = self.current_floor if floor_key is None else floor_key
        return tuple(self.markers_by_floor.get(key, ()))

    def marker_counts(self, floor_key: str | None = None) -> dict[str, int]:
        key = self.current_floor if floor_key is None else floor_key
        markers = self.markers_by_floor.get(key, ())
        return {
            layer: sum(1 for marker in markers if marker.layer == layer)
            for layer, _, _ in MARKER_LAYERS
        }

    def find_marker(self, marker_id: str) -> MapMarker | None:
        for markers in self.markers_by_floor.values():
            for marker in markers:
                if marker.id == marker_id:
                    return marker
        return None

    def marker_floor(self, marker_id: str) -> str | None:
        location = self._floor_of_marker(marker_id)
        return location[0] if location is not None else None

    def floor_size(self, floor_key: str | None = None) -> tuple[float, float] | None:
        key = self.current_floor if floor_key is None else floor_key
        logical = self._logical_size_for_floor(key)
        if logical is None:
            return None
        return logical.width(), logical.height()

    def _floor_of_marker(self, marker_id: str) -> tuple[str, int] | None:
        for floor_key, markers in self.markers_by_floor.items():
            for index, marker in enumerate(markers):
                if marker.id == marker_id:
                    return floor_key, index
        return None

    def _new_marker_id(self) -> str:
        existing = {
            marker.id
            for markers in self.markers_by_floor.values()
            for marker in markers
        }
        while True:
            candidate = f"marker-{uuid.uuid4().hex[:10]}"
            if candidate not in existing:
                return candidate

    def _normalize_kind(self, layer: str, kind) -> str | None:
        allowed = KINDS_BY_LAYER.get(layer)
        if allowed is None:
            return None
        if kind is None or kind == "":
            return DEFAULT_KIND_BY_LAYER[layer]
        return kind if kind in allowed else None

    def _clamp_to_floor(self, floor_key: str, x: float, y: float) -> tuple[float, float]:
        logical = self._logical_size_for_floor(floor_key)
        if logical is None:
            return float(x), float(y)
        return (
            max(0.0, min(logical.width(), float(x))),
            max(0.0, min(logical.height(), float(y))),
        )

    def add_marker(self, layer: str, label: str, x: float, y: float,
                   kind: str = "", floor: str | None = None) -> MapMarker | None:
        if self.calibration_active or layer not in KINDS_BY_LAYER:
            return None
        floor_key = self.current_floor if floor is None else floor
        markers = self.markers_by_floor.get(floor_key)
        if markers is None:
            return None
        text = str(label).strip()
        if not text or not _is_number(x) or not _is_number(y):
            return None
        normalized_kind = self._normalize_kind(layer, kind)
        if normalized_kind is None:
            return None
        if any(marker.label == text for marker in markers):
            return None
        cx, cy = self._clamp_to_floor(floor_key, x, y)
        marker = MapMarker(
            layer, text, cx, cy, normalized_kind, self._new_marker_id()
        )
        markers.append(marker)
        self._save_markers()
        self.update()
        self.markers_changed.emit()
        return marker

    def update_marker(self, marker_id: str, *, label: str | None = None,
                      layer: str | None = None, kind: str | None = None,
                      x: float | None = None, y: float | None = None,
                      floor: str | None = None) -> bool:
        if self.calibration_active:
            return False
        location = self._floor_of_marker(marker_id)
        if location is None:
            return False
        old_floor, index = location
        marker = self.markers_by_floor[old_floor][index]
        new_floor = old_floor if floor is None else floor
        if new_floor not in self.markers_by_floor:
            return False
        new_layer = marker.layer if layer is None else layer
        if new_layer not in KINDS_BY_LAYER:
            return False
        new_label = marker.label if label is None else str(label).strip()
        if not new_label:
            return False
        if kind is None:
            if marker.kind in KINDS_BY_LAYER[new_layer]:
                new_kind = marker.kind
            else:
                new_kind = DEFAULT_KIND_BY_LAYER[new_layer]
        else:
            new_kind = self._normalize_kind(new_layer, kind)
            if new_kind is None:
                return False
        target_markers = self.markers_by_floor[new_floor]
        if any(other.id != marker_id and other.label == new_label
               for other in target_markers):
            return False
        new_x = marker.x if x is None else x
        new_y = marker.y if y is None else y
        if not _is_number(new_x) or not _is_number(new_y):
            return False
        cx, cy = self._clamp_to_floor(new_floor, new_x, new_y)
        updated = replace(
            marker, label=new_label, layer=new_layer, kind=new_kind,
            x=cx, y=cy,
        )
        if new_floor == old_floor:
            self.markers_by_floor[old_floor][index] = updated
        else:
            self.markers_by_floor[old_floor].pop(index)
            target_markers.append(updated)
        self._save_markers()
        self.update()
        self.markers_changed.emit()
        return True

    def remove_marker(self, marker_id: str) -> bool:
        if self.calibration_active:
            return False
        location = self._floor_of_marker(marker_id)
        if location is None:
            return False
        floor_key, index = location
        self.markers_by_floor[floor_key].pop(index)
        self._save_markers()
        self.update()
        self.markers_changed.emit()
        return True

    def reset_markers(self) -> None:
        if self.calibration_active:
            return
        self.markers_by_floor = {
            key: list(value) for key, value in MARKERS_BY_FLOOR.items()
        }
        self._save_markers()
        self.update()
        self.markers_changed.emit()

    def move_marker(self, label: str, x: float, y: float) -> bool:
        if not self.calibration_active:
            return False
        logical = self._logical_size()
        if logical is None:
            return False
        x = max(0.0, min(logical.width(), float(x)))
        y = max(0.0, min(logical.height(), float(y)))
        markers = self.markers_by_floor.get(self.current_floor, [])
        for index, marker in enumerate(markers):
            if marker.label == label:
                markers[index] = replace(marker, x=x, y=y)
                self.update()
                return True
        return False

    def start_calibration(self) -> None:
        if self.calibration_active:
            return
        self.calibration_active = True
        self._calibration_snapshot = list(self.markers_by_floor.get(self.current_floor, []))
        self._dragging = False
        self._dragging_marker = None
        self.floor_selector.setEnabled(False)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        self.calibration_changed.emit(True)

    def _load_markers(self) -> None:
        if self.marker_store is None:
            return
        try:
            data = json.loads(self.marker_store.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if data.get("version") == MARKER_STORE_VERSION or "markers" in data:
            self._load_v2_markers(data.get("markers"))
            return
        self._load_legacy_marker_positions(data)

    def _load_v2_markers(self, raw_markers) -> None:
        if not isinstance(raw_markers, dict):
            return
        seen_ids: set[str] = set()
        for floor_key in self.markers_by_floor:
            if floor_key not in raw_markers:
                continue
            entries = raw_markers.get(floor_key)
            if not isinstance(entries, list):
                continue
            markers: list[MapMarker] = []
            seen_labels: set[str] = set()
            for index, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    continue
                layer = entry.get("layer")
                label = entry.get("label")
                x = entry.get("x")
                y = entry.get("y")
                if layer not in KINDS_BY_LAYER or not isinstance(label, str):
                    continue
                label = label.strip()
                if not label or label in seen_labels:
                    continue
                if not _is_number(x) or not _is_number(y):
                    continue
                kind = self._normalize_kind(layer, entry.get("kind"))
                if kind is None:
                    continue
                marker_id = entry.get("id")
                if not isinstance(marker_id, str) or not marker_id.strip() \
                        or marker_id in seen_ids:
                    marker_id = f"{floor_key}-{index}"
                    suffix = 1
                    while marker_id in seen_ids:
                        marker_id = f"{floor_key}-{index}-{suffix}"
                        suffix += 1
                marker_id = marker_id.strip()
                seen_ids.add(marker_id)
                seen_labels.add(label)
                cx, cy = self._clamp_to_floor(floor_key, x, y)
                markers.append(MapMarker(
                    layer, label, cx, cy, kind, marker_id
                ))
            self.markers_by_floor[floor_key] = markers

    def _load_legacy_marker_positions(self, data: dict) -> None:
        for floor_key, markers in self.markers_by_floor.items():
            positions = data.get(floor_key)
            if not isinstance(positions, dict):
                continue
            for index, marker in enumerate(markers):
                position = positions.get(marker.label)
                if not isinstance(position, (list, tuple)) or len(position) != 2:
                    continue
                x, y = position
                if not _is_number(x) or not _is_number(y):
                    continue
                markers[index] = replace(marker, x=float(x), y=float(y))

    def _save_markers(self) -> None:
        if self.marker_store is None:
            return
        data = {
            "version": MARKER_STORE_VERSION,
            "markers": {
                floor_key: [
                    {
                        "id": marker.id,
                        "layer": marker.layer,
                        "label": marker.label,
                        "x": marker.x,
                        "y": marker.y,
                        "kind": marker.kind,
                    }
                    for marker in markers
                ]
                for floor_key, markers in self.markers_by_floor.items()
            },
        }
        try:
            self.marker_store.parent.mkdir(parents=True, exist_ok=True)
            self.marker_store.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def confirm_calibration(self) -> None:
        if not self.calibration_active:
            return
        self._save_markers()
        self.calibration_active = False
        self._calibration_snapshot = []
        self._dragging_marker = None
        self._marker_drag_offset = QPointF()
        self.floor_selector.setEnabled(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()
        self.calibration_changed.emit(False)

    def cancel_calibration(self) -> None:
        if not self.calibration_active:
            return
        self.markers_by_floor[self.current_floor] = list(self._calibration_snapshot)
        self.calibration_active = False
        self._calibration_snapshot = []
        self._dragging_marker = None
        self._marker_drag_offset = QPointF()
        self.floor_selector.setEnabled(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()
        self.calibration_changed.emit(False)

    def set_floor(self, key: str) -> None:
        if self.calibration_active:
            return
        if key not in self.renderers:
            return
        changed = key != self.current_floor
        self.current_floor = key
        index = self.floor_selector.findData(key)
        if index >= 0 and self.floor_selector.currentIndex() != index:
            self.floor_selector.blockSignals(True)
            self.floor_selector.setCurrentIndex(index)
            self.floor_selector.blockSignals(False)
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()
        if changed:
            self.floor_changed.emit(key)

    def _on_selector_changed(self, index: int) -> None:
        key = self.floor_selector.itemData(index)
        if key:
            self.set_floor(key)

    def _logical_size(self) -> QSizeF | None:
        return self._logical_size_for_floor(self.current_floor)

    def _logical_size_for_floor(self, floor_key: str) -> QSizeF | None:
        renderer = self.renderers.get(floor_key)
        if renderer is None:
            return None
        box = renderer.viewBoxF()
        if box.width() > 0 and box.height() > 0:
            return QSizeF(box.width(), box.height())
        default = renderer.defaultSize()
        if default.width() > 0 and default.height() > 0:
            return QSizeF(default.width(), default.height())
        return None

    def _base_size(self) -> QSizeF | None:
        logical = self._logical_size()
        if logical is None or self.width() <= 0 or self.height() <= 0:
            return None
        available_width = max(1.0, self.width() - self.VIEW_PADDING * 2)
        available_height = max(1.0, self.height() - self.VIEW_PADDING * 2)
        scale = min(available_width / logical.width(), available_height / logical.height())
        return QSizeF(logical.width() * scale, logical.height() * scale)

    def _map_rect(self) -> QRectF:
        base = self._base_size()
        if base is None:
            return QRectF()
        width = base.width() * self._zoom
        height = base.height() * self._zoom
        center = QPointF(
            self.width() / 2.0 + self._pan.x(),
            self.height() / 2.0 + self._pan.y(),
        )
        return QRectF(center.x() - width / 2.0, center.y() - height / 2.0, width, height)

    def _clamp_pan(self) -> None:
        base = self._base_size()
        if base is None:
            self._pan = QPointF(0.0, 0.0)
            return
        map_width = base.width() * self._zoom
        map_height = base.height() * self._zoom
        max_x = max(0.0, (map_width - self.width()) / 2.0)
        max_y = max(0.0, (map_height - self.height()) / 2.0)
        self._pan = QPointF(
            max(-max_x, min(max_x, self._pan.x())),
            max(-max_y, min(max_y, self._pan.y())),
        )

    def zoom_by(self, factor: float, anchor: QPointF | None = None) -> None:
        if self.calibration_active or factor <= 0:
            return
        old_zoom = self._zoom
        new_zoom = max(1.0, min(self.MAX_ZOOM, old_zoom * factor))
        if abs(new_zoom - old_zoom) < 1e-6:
            return
        if anchor is None:
            anchor = QPointF(self.width() / 2.0, self.height() / 2.0)
        relative = anchor - QPointF(self.width() / 2.0, self.height() / 2.0)
        ratio = new_zoom / old_zoom
        self._pan = relative - (relative - self._pan) * ratio
        self._zoom = new_zoom
        self._clamp_pan()
        self.update()
        self.zoom_changed.emit(self._zoom)

    def pan_by(self, delta: QPointF) -> None:
        if self.calibration_active or self._zoom <= 1.0:
            return
        self._pan = QPointF(self._pan.x() + delta.x(), self._pan.y() + delta.y())
        self._clamp_pan()
        self.update()

    def wheelEvent(self, event):
        if self.calibration_active:
            event.accept()
            return
        delta = event.angleDelta().y()
        if delta:
            self.zoom_by(1.15 ** (delta / 120.0), event.position())
            event.accept()
            return
        super().wheelEvent(event)

    def _marker_screen_position(self, marker: MapMarker) -> QPointF | None:
        logical = self._logical_size()
        target = self._map_rect()
        if logical is None or target.isEmpty():
            return None
        return QPointF(
            target.left() + marker.x / logical.width() * target.width(),
            target.top() + marker.y / logical.height() * target.height(),
        )

    def _marker_at(self, position: QPointF) -> MapMarker | None:
        for marker in self.visible_markers():
            screen = self._marker_screen_position(marker)
            if screen is None:
                continue
            if abs(screen.x() - position.x()) <= 14 and abs(screen.y() - position.y()) <= 14:
                return marker
        return None

    def mousePressEvent(self, event):
        if self.calibration_active:
            if event.button() == Qt.MouseButton.LeftButton:
                marker = self._marker_at(event.position())
                if marker is not None:
                    screen = self._marker_screen_position(marker)
                    if screen is not None:
                        self._dragging_marker = marker
                        self._marker_drag_offset = event.position() - screen
                        self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._zoom > 1.0:
            self._dragging = True
            self._drag_origin = event.position()
            self._drag_pan = QPointF(self._pan)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.calibration_active:
            if self._dragging_marker is not None and event.buttons() & Qt.MouseButton.LeftButton:
                logical = self._logical_size()
                target = self._map_rect()
                if logical is not None and not target.isEmpty():
                    cursor = event.position() - self._marker_drag_offset
                    x = (cursor.x() - target.left()) / target.width() * logical.width()
                    y = (cursor.y() - target.top()) / target.height() * logical.height()
                    self.move_marker(self._dragging_marker.label, x, y)
                event.accept()
                return
            super().mouseMoveEvent(event)
            return
        if self._dragging and event.buttons() & Qt.MouseButton.LeftButton:
            delta = event.position() - self._drag_origin
            self._pan = QPointF(
                self._drag_pan.x() + delta.x(),
                self._drag_pan.y() + delta.y(),
            )
            self._clamp_pan()
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.calibration_active:
            if event.button() == Qt.MouseButton.LeftButton and self._dragging_marker is not None:
                self._dragging_marker = None
                self._marker_drag_offset = QPointF()
                self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._clamp_pan()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = self._palette.radius
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.fillPath(path, QBrush(QColor(self._palette.sunken)))
        painter.save()
        painter.setClipPath(path)

        renderer = self.current_renderer
        if renderer is not None:
            target = self._map_rect()
            if not target.isEmpty():
                renderer.render(painter, target)
                self._paint_markers(painter)
        else:
            painter.setPen(QColor(self._palette.muted))
            painter.drawText(
                rect.adjusted(20, 20, -20, -20),
                Qt.AlignmentFlag.AlignCenter,
                "未找到立交桥 SVG 地图文件",
            )
        painter.restore()

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(self._palette.line), 1))
        painter.drawRoundedRect(rect, radius, radius)

    def _paint_markers(self, painter: QPainter) -> None:
        markers = self.visible_markers()
        logical = self._logical_size()
        target = self._map_rect()
        if not markers or logical is None or target.isEmpty():
            return
        font = QFont(self.font())
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        for marker in markers:
            x = target.left() + marker.x / logical.width() * target.width()
            y = target.top() + marker.y / logical.height() * target.height()
            if x < -40 or x > self.width() + 40 or y < -40 or y > self.height() + 40:
                continue
            color = QColor(MARKER_COLORS.get(marker.kind, self._palette.accent))
            painter.save()
            painter.setPen(QPen(QColor("#0b1116"), 2))
            painter.setBrush(color)
            if marker.layer == "transits":
                points = QPolygonF([
                    QPointF(x, y - 8), QPointF(x + 8, y),
                    QPointF(x, y + 8), QPointF(x - 8, y),
                ])
                painter.drawPolygon(points)
            else:
                painter.drawRoundedRect(QRectF(x - 8, y - 8, 16, 16), 4, 4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#0b1116"))
            painter.drawEllipse(QPointF(x, y), 2.4, 2.4)

            metrics = painter.fontMetrics()
            text = marker.label
            text_width = metrics.horizontalAdvance(text) + 12
            text_height = metrics.height() + 6
            label_rect = QRectF(x + 12, y - text_height / 2, text_width, text_height)
            if label_rect.right() > self.width() - 6:
                label_rect.moveRight(x - 12)
            if label_rect.left() < 6:
                label_rect.moveLeft(6)
            if label_rect.top() < 6:
                label_rect.moveTop(6)
            if label_rect.bottom() > self.height() - 6:
                label_rect.moveBottom(self.height() - 6)
            border = QColor(color)
            border.setAlpha(160)
            painter.setPen(QPen(border, 1))
            painter.setBrush(QColor(8, 12, 16, 215))
            painter.drawRoundedRect(label_rect, 4, 4)
            painter.setPen(QColor("#f2ece2"))
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, text)
            painter.restore()
