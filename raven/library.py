import json
import logging
from dataclasses import asdict, dataclass, field, replace
from math import isfinite
from pathlib import Path
from unicodedata import normalize
from uuid import uuid4

from PySide6.QtCore import QByteArray, QFileDevice, QIODevice, QObject, QSaveFile, Signal

from . import DATA_DIR
from .hotkey import HUNT_SHORTCUTS, TARKOV_SHORTCUTS, shortcut_codes
from .quick_marks import MARK_SIZE_DEFAULT, MARK_SIZES

logger = logging.getLogger(__name__)
DEFAULT_MAP_ID = "stillwater"
LEGACY_MAP_ID = "ashwater"
MAP_LABEL_LANGUAGES = {"zh": "中文", "bilingual": "中英双语", "en": "英文"}
UPDATE_MODES = {"auto": "退出时更新", "notify": "仅提醒", "manual": "手动检查"}
THEMES = {"copper": "暮铜渡鸦", "atlas": "雾白图志", "signal": "深海信号"}


def search_key(text: str) -> str:
    return " ".join(normalize("NFKC", text).casefold().split())


@dataclass(frozen=True)
class Card:
    id: str
    section: str
    name: str
    english_name: str
    aliases: list[str]
    summary: str
    notes: str
    wiki_page: str
    wiki_revision: int
    wiki_anchor: str = ""
    wiki_image: str = ""
    ammo_type: str = ""
    ammo_type_en: str = ""
    weapon_type_en: str = ""
    slot_size: int = 0
    price: int | None = None
    weapon_stats: dict = field(default_factory=dict)
    health: int = 0
    xp: int = 0
    banish_xp: int = 0
    multipliers: dict[str, float | None] = field(default_factory=dict)
    encounter_details: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def filter_sections(self) -> tuple[str, ...]:
        if self.wiki_page.startswith("Weapons/"):
            return (self.ammo_type, "武器") if self.ammo_type else ("武器",)
        return (self.section,)

    @property
    def wiki_key(self) -> str:
        return f"{self.wiki_page}#{self.wiki_anchor}" if self.wiki_anchor else self.wiki_page

    def matches(self, query: str) -> bool:
        category = "首领 Boss" if self.section == "首领" else self.section
        title = search_key(" ".join(
            part for part in (
                self.name, self.english_name, category, *self.filter_sections,
                self.ammo_type_en, self.weapon_type_en, *self.aliases,
            ) if part
        ))
        return all(word in title for word in search_key(query).split())


# 分类筛选的菜单结构：(显示名, 子项)。子项为空表示该项本身可直接筛选；
# 否则父项只作为分组，子项为 (显示名, 匹配的 Card.filter_sections 键)。
CATEGORY_TREE = (
    ("武器", (
        ("全部武器", ("武器", "紧凑弹药", "中型弹", "长型弹药", "特殊长型弹药", "霰弹枪", "特殊弹药", "近战武器")),
        ("紧凑弹药", ("紧凑弹药",)),
        ("中型弹", ("中型弹",)),
        ("长型弹药", ("长型弹药",)),
        ("特殊长型弹药", ("特殊长型弹药",)),
        ("霰弹枪", ("霰弹枪",)),
        ("特殊弹药", ("特殊弹药",)),
        ("近战武器", ("近战武器",)),
    )),
    ("弹药", ()),
    ("装备", (
        ("全部装备", ("工具", "消耗品", "塔罗牌")),
        ("工具", ("工具",)),
        ("消耗品", ("消耗品",)),
        ("塔罗牌", ("塔罗牌",)),
    )),
    ("目标", (
        ("全部目标", ("首领", "野外目标", "怪物")),
        ("首领", ("首领",)),
        ("野外目标", ("野外目标",)),
        ("怪物", ("怪物",)),
    )),
    ("特质", (
        ("全部特质", ("猎人特质", "活动特质", "历史特质")),
        ("猎人特质", ("猎人特质",)),
        ("活动特质", ("活动特质",)),
        ("历史特质", ("历史特质",)),
    )),
    ("基础机制", ()),
)


def load_cards() -> list[Card]:
    folder = DATA_DIR
    stats_file = folder / "weapon_stats.json"
    stats = json.loads(stats_file.read_text(encoding="utf-8")).get("weapons", {}) if stats_file.exists() else {}
    cards = []
    for name in ("catalog.json", "arsenal.json"):
        for entry in json.loads((folder / name).read_text(encoding="utf-8")):
            if entry["id"] in stats:
                entry = {**entry, "weapon_stats": stats[entry["id"]]}
            cards.append(Card(**entry))
    return cards


def write_json(path: Path, data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    file = QSaveFile(str(path))
    if not file.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(file.errorString())
    if file.write(payload) != len(payload) or file.error() != QFileDevice.FileError.NoError:
        raise OSError(file.errorString())
    if not file.commit():
        raise OSError(file.errorString())


@dataclass(frozen=True)
class MapPin:
    """Legacy personal marker kept for reading old settings files."""

    id: str
    name: str
    x: float
    y: float
    map_id: str = DEFAULT_MAP_ID

    @classmethod
    def from_json(cls, value: object):
        if not isinstance(value, dict):
            return None
        pin_id, name = value.get("id"), value.get("name")
        x, y = value.get("x"), value.get("y")
        if not isinstance(pin_id, str) or not pin_id or not isinstance(name, str) or not name.strip():
            return None
        if not all(type(point) in (int, float) and abs(point) <= 100_000 and isfinite(point)
                   for point in (x, y)):
            return None
        map_id = value.get("map_id", LEGACY_MAP_ID)
        if not isinstance(map_id, str) or not map_id:
            return None
        return cls(pin_id, name.strip()[:48], x, y, map_id)


MARKER_SHAPES = ("diamond", "star", "fan", "hexagon", "pentagon")
MARKER_COLORS = (
    "#d64f3f", "#f28c4f", "#e8b84b", "#82b144", "#4aaa7a", "#22b0ad",
    "#63b8e6", "#5a74e6", "#b585ef", "#e073a8", "#a86b3c", "#93a5b3",
)
DEFAULT_MARKER_SHAPE = MARKER_SHAPES[0]
DEFAULT_MARKER_COLOR = MARKER_COLORS[0]
MARKER_NAME_LIMIT = 48
MARKER_SCALE_MIN = 0.5
MARKER_SCALE_MAX = 2.0
MARKER_OPACITY_MIN = 0.1
MARKER_OPACITY_MAX = 1.0
DEFAULT_CATEGORY_NAME = "个人标记"


def custom_layer_key(category_id: str) -> str:
    return f"custom:{category_id}"


def default_marker_name(existing) -> str:
    """Return the smallest unused 个人标记N name among the given names."""
    used = set()
    for name in existing:
        if isinstance(name, str) and name.startswith(DEFAULT_CATEGORY_NAME):
            suffix = name[len(DEFAULT_CATEGORY_NAME):]
            if suffix.isascii() and suffix.isdigit():
                used.add(int(suffix))
    index = 1
    while index in used:
        index += 1
    return f"{DEFAULT_CATEGORY_NAME}{index}"


def clamp_marker_scale(value) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        return 1.0
    return min(MARKER_SCALE_MAX, max(MARKER_SCALE_MIN, round(float(value), 2)))


@dataclass(frozen=True)
class MarkerCategory:
    id: str
    name: str
    shape: str = DEFAULT_MARKER_SHAPE
    color: str = DEFAULT_MARKER_COLOR
    scale: float = 1.0

    @classmethod
    def from_json(cls, value: object):
        if not isinstance(value, dict):
            return None
        category_id = value.get("id")
        if not isinstance(category_id, str) or not category_id:
            return None
        name = value.get("name")
        name = name.strip()[:MARKER_NAME_LIMIT] if isinstance(name, str) else ""
        shape = value.get("shape")
        if shape not in MARKER_SHAPES:
            shape = DEFAULT_MARKER_SHAPE
        color = value.get("color")
        if color not in MARKER_COLORS:
            color = DEFAULT_MARKER_COLOR
        return cls(category_id, name, shape, color, clamp_marker_scale(value.get("scale")))


@dataclass(frozen=True)
class MapMarker:
    id: str
    category_id: str
    name: str
    x: float
    y: float
    map_id: str = DEFAULT_MAP_ID

    @classmethod
    def from_json(cls, value: object):
        if not isinstance(value, dict):
            return None
        marker_id, category_id = value.get("id"), value.get("category_id")
        name = value.get("name")
        x, y = value.get("x"), value.get("y")
        if not isinstance(marker_id, str) or not marker_id:
            return None
        if not isinstance(category_id, str) or not category_id or not isinstance(name, str):
            return None
        if not all(type(point) in (int, float) and abs(point) <= 100_000 and isfinite(point)
                   for point in (x, y)):
            return None
        map_id = value.get("map_id", LEGACY_MAP_ID)
        if not isinstance(map_id, str) or not map_id:
            return None
        return cls(marker_id, category_id, name.strip()[:MARKER_NAME_LIMIT], float(x), float(y), map_id)


TARKOV_MODULE_DEFAULTS = {
    **TARKOV_SHORTCUTS,
    "map_id": "interchange-outdoor",
    "radar_enabled": False,
    "overlay": {
        "geometry": None,
        "locked": True,
        "follow": True,
        "zoom": 2.5,
        "mode": "local",
        "show_markers": True,
        "layer_visibility": {"extracts": True, "transits": True},
    },
    "position_timeout_s": 300,
    "screenshot_dir": "",
}


def default_modules() -> dict:
    tarkov = dict(TARKOV_MODULE_DEFAULTS)
    tarkov["overlay"] = dict(TARKOV_MODULE_DEFAULTS["overlay"])
    tarkov["overlay"]["layer_visibility"] = dict(TARKOV_MODULE_DEFAULTS["overlay"]["layer_visibility"])
    return {"tarkov": tarkov}


def _valid_geometry(value) -> list[int] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    if not all(type(item) is int for item in value):
        return None
    x, y, w, h = value
    if w <= 0 or h <= 0:
        return None
    return [x, y, w, h]


def sanitize_tarkov_module(value: object, defaults: dict) -> dict:
    """Merge a stored tarkov module block onto defaults; invalid fields fall back."""
    result = {
        **{key: defaults[key] for key in TARKOV_SHORTCUTS},
        "map_id": defaults["map_id"],
        "radar_enabled": defaults["radar_enabled"],
        "overlay": {
            **defaults["overlay"],
            "layer_visibility": dict(defaults["overlay"]["layer_visibility"]),
        },
        "position_timeout_s": defaults["position_timeout_s"],
        "screenshot_dir": defaults["screenshot_dir"],
    }
    if not isinstance(value, dict):
        return result
    if isinstance(value.get("map_id"), str) and value["map_id"].strip():
        result["map_id"] = value["map_id"].strip()
    if isinstance(value.get("radar_enabled"), bool):
        result["radar_enabled"] = value["radar_enabled"]
    timeout = value.get("position_timeout_s")
    if type(timeout) is int and 10 <= timeout <= 86_400:
        result["position_timeout_s"] = timeout
    directory = value.get("screenshot_dir")
    if isinstance(directory, str) and len(directory) <= 512:
        result["screenshot_dir"] = directory.strip()
    for key in TARKOV_SHORTCUTS:
        label = value.get(key)
        if isinstance(label, str):
            try:
                shortcut_codes(label)
            except ValueError:
                continue
            result[key] = label
    overlay = value.get("overlay")
    if isinstance(overlay, dict):
        geometry = overlay.get("geometry")
        if geometry is None:
            result["overlay"]["geometry"] = None
        else:
            valid = _valid_geometry(geometry)
            if valid is not None:
                result["overlay"]["geometry"] = valid
        for key in ("locked", "follow", "show_markers"):
            if isinstance(overlay.get(key), bool):
                result["overlay"][key] = overlay[key]
        mode = overlay.get("mode")
        if mode in ("local", "overview"):
            result["overlay"]["mode"] = mode
        zoom = overlay.get("zoom")
        if type(zoom) in (int, float) and isfinite(zoom) and 0.5 <= zoom <= 10.0:
            result["overlay"]["zoom"] = float(zoom)
        layers = overlay.get("layer_visibility")
        if isinstance(layers, dict):
            for key, visible in layers.items():
                if isinstance(key, str) and isinstance(visible, bool):
                    result["overlay"]["layer_visibility"][key] = visible
    return result


class Preferences(QObject):
    translation_changed = Signal(str)
    option_changed = Signal(str)
    module_option_changed = Signal(str, str)
    favorites_changed = Signal()
    markers_changed = Signal()
    quick_mark_size_preview = Signal(int)
    save_failed = Signal(str)

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.options = dict(theme="copper",
                            auto_cache=True, map_id=DEFAULT_MAP_ID,
                            overlay_auto_map=True, overlay_key_mode="toggle",
                            cache_dir="", map_layers=["Compounds"], map_label_language="zh",
                            marker_opacity=1.0, quick_mark_size=MARK_SIZE_DEFAULT,
                            update_last_check_at=0.0, update_etag="", update_manifest_cache="",
                            update_skipped_version="", update_mode="auto", update_expected="",
                            **HUNT_SHORTCUTS)
        self.modules = default_modules()
        self.favorites: set[str] = set()
        self.windows: dict[str, str] = {}
        self.marker_categories: dict[str, MarkerCategory] = {}
        self.markers: dict[str, MapMarker] = {}
        self.translations: dict[str, dict] = {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected a settings object")
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            logger.warning("Could not read %s; using defaults", path, exc_info=True)
            return

        options = data.get("options")
        if isinstance(options, dict):
            for key, default in self.options.items():
                value = options.get(key)
                if type(value) is type(default):
                    if key == "map_label_language" and value not in MAP_LABEL_LANGUAGES:
                        continue
                    if key == "overlay_key_mode" and value not in ("hold", "toggle"):
                        continue
                    if key == "update_mode" and value not in UPDATE_MODES:
                        continue
                    if key == "theme" and value not in THEMES:
                        continue
                    if key in HUNT_SHORTCUTS:
                        try:
                            shortcut_codes(value)
                        except ValueError:
                            continue
                    if key == "map_layers":
                        value = list(dict.fromkeys(group for group in value
                                                   if isinstance(group, str) and 0 < len(group) <= 80))
                    if key == "quick_mark_size" and value not in MARK_SIZES:
                        continue
                    if key == "marker_opacity":
                        value = min(MARKER_OPACITY_MAX, max(MARKER_OPACITY_MIN, round(value, 2)))
                    if key == "map_id" and value == LEGACY_MAP_ID:
                        value = DEFAULT_MAP_ID
                    self.options[key] = value
        modules = data.get("modules")
        tarkov = modules.get("tarkov") if isinstance(modules, dict) else None
        legacy = sanitize_tarkov_module(options, self.modules["tarkov"])
        defaults = {**self.modules["tarkov"], **{key: legacy[key] for key in TARKOV_SHORTCUTS}}
        self.modules["tarkov"] = sanitize_tarkov_module(tarkov, defaults)
        favorites = data.get("favorites")
        if isinstance(favorites, list):
            self.favorites.update(item for item in favorites if isinstance(item, str))
            if "leech" in self.favorites:
                self.favorites.remove("leech")
                self.favorites.add("meathead")
        windows = data.get("windows")
        if isinstance(windows, dict):
            self.windows.update(
                (name, value) for name, value in windows.items()
                if name != "floating" and isinstance(value, str)
            )
        categories = data.get("marker_categories")
        if isinstance(categories, list):
            for entry in categories:
                category = MarkerCategory.from_json(entry)
                if category is not None and category.id not in self.marker_categories:
                    self.marker_categories[category.id] = category
        markers = data.get("markers")
        if isinstance(markers, list):
            for entry in markers:
                marker = MapMarker.from_json(entry)
                if (marker is not None and marker.category_id in self.marker_categories
                        and marker.id not in self.markers):
                    self.markers[marker.id] = marker
        self.migrate_legacy_pins(data.get("pins"))
        self.fill_default_marker_names()
        translations = data.get("translations")
        if isinstance(translations, dict):
            for card_id, entry in translations.items():
                if not isinstance(entry, dict):
                    continue
                summary, notes, revision = (entry.get(key) for key in ("summary", "notes", "wiki_revision"))
                if self.valid_translation(summary, notes, revision):
                    self.translations[card_id] = dict(summary=summary, notes=notes, wiki_revision=revision)

    @staticmethod
    def valid_translation(summary, notes, revision) -> bool:
        return (isinstance(summary, str) and bool(summary.strip()) and isinstance(notes, str)
                and type(revision) is int and revision > 0)

    @property
    def default_cache_root(self) -> Path:
        return self.path.parent / "wiki"

    @property
    def cache_root(self) -> Path:
        value = self.options.get("cache_dir")
        if isinstance(value, str) and value.strip():
            path = Path(value).expanduser()
            if path.is_absolute():
                return path
        return self.default_cache_root

    def translated_card(self, card: Card) -> Card:
        changes = self.translations.get(card.id)
        return replace(card, **changes) if changes else card

    def save_translation(self, card: Card, summary: str, notes: str, revision: int) -> bool:
        if not self.valid_translation(summary, notes, revision):
            return False
        return self.merge_translations({
            card.id: dict(summary=summary.strip(), notes=notes.strip(), wiki_revision=revision)
        })

    def merge_translations(self, entries: dict[str, dict]) -> bool:
        changed = {key: value for key, value in entries.items() if self.translations.get(key) != value}
        if not changed:
            return True
        previous = self.translations
        self.translations = {**previous, **changed}
        if not self.save():
            self.translations = previous
            return False
        for card_id in changed:
            self.translation_changed.emit(card_id)
        return True

    def set_option(self, key, value) -> bool:
        if key == "quick_mark_size" and (type(value) is not int or value not in MARK_SIZES):
            return False
        previous = self.options[key]
        self.options[key] = value
        if not self.save():
            self.options[key] = previous
            return False
        self.option_changed.emit(key)
        return True

    def module_option(self, module: str, key: str):
        return self.modules[module][key]

    def set_module_option(self, module: str, key: str, value) -> bool:
        previous = self.modules[module][key]
        self.modules[module][key] = value
        if not self.save():
            self.modules[module][key] = previous
            return False
        self.module_option_changed.emit(module, key)
        return True

    def tarkov_overlay(self) -> dict:
        return self.modules["tarkov"]["overlay"]

    def set_tarkov_overlay(self, **changes) -> bool:
        overlay = self.modules["tarkov"]["overlay"]
        previous = dict(overlay)
        overlay.update(changes)
        if not self.save():
            overlay.clear()
            overlay.update(previous)
            return False
        for key in changes:
            self.module_option_changed.emit("tarkov", f"overlay.{key}")
        return True

    def migrate_legacy_pins(self, pins: object) -> None:
        legacy = []
        if isinstance(pins, list):
            legacy = [pin for pin in (MapPin.from_json(entry) for entry in pins) if pin is not None]
        layers = self.options["map_layers"]
        if legacy and not self.marker_categories and not self.markers:
            category = MarkerCategory(uuid4().hex, DEFAULT_CATEGORY_NAME)
            self.marker_categories[category.id] = category
            for pin in legacy:
                if pin.id not in self.markers:
                    self.markers[pin.id] = MapMarker(
                        pin.id, category.id, pin.name, pin.x, pin.y, pin.map_id
                    )
            key = custom_layer_key(category.id)
            if "personal" in layers:
                self.options["map_layers"] = list(dict.fromkeys(
                    key if group == "personal" else group for group in layers
                ))
        if "personal" in self.options["map_layers"]:
            self.options["map_layers"] = [
                group for group in self.options["map_layers"] if group != "personal"
            ]

    def fill_default_marker_names(self) -> None:
        category_names = {category.name for category in self.marker_categories.values() if category.name}
        for category_id, category in list(self.marker_categories.items()):
            if not category.name:
                name = default_marker_name(category_names)
                category_names.add(name)
                self.marker_categories[category_id] = replace(category, name=name)
        marker_names = {marker.name for marker in self.markers.values() if marker.name}
        for marker_id, marker in list(self.markers.items()):
            if not marker.name:
                name = default_marker_name(marker_names)
                marker_names.add(name)
                self.markers[marker_id] = replace(marker, name=name)

    def next_category_name(self) -> str:
        return default_marker_name(category.name for category in self.marker_categories.values())

    def next_marker_name(self) -> str:
        return default_marker_name(marker.name for marker in self.markers.values())

    def category_marker_count(self, category_id: str) -> int:
        return sum(1 for marker in self.markers.values() if marker.category_id == category_id)

    def normalize_category(self, category_id: str, name: str, shape: str, color: str, scale: float) -> MarkerCategory:
        clean_name = name.strip()[:MARKER_NAME_LIMIT] if isinstance(name, str) else ""
        if not clean_name:
            clean_name = default_marker_name(
                category.name for cid, category in self.marker_categories.items() if cid != category_id
            )
        if shape not in MARKER_SHAPES:
            shape = DEFAULT_MARKER_SHAPE
        if color not in MARKER_COLORS:
            color = DEFAULT_MARKER_COLOR
        return MarkerCategory(category_id, clean_name, shape, color, clamp_marker_scale(scale))

    def add_category(self, name: str = "", shape: str = DEFAULT_MARKER_SHAPE,
                     color: str = DEFAULT_MARKER_COLOR, scale: float = 1.0) -> MarkerCategory | None:
        category_id = uuid4().hex
        category = self.normalize_category(category_id, name, shape, color, scale)
        previous_layers = self.options["map_layers"]
        layer_key = custom_layer_key(category_id)
        if layer_key not in previous_layers:
            self.options["map_layers"] = [*previous_layers, layer_key]
        if not self.replace_marker_data({**self.marker_categories, category_id: category}, self.markers):
            self.options["map_layers"] = previous_layers
            return None
        if self.options["map_layers"] != previous_layers:
            self.option_changed.emit("map_layers")
        return category

    def update_category(self, category_id: str, *, name: str, shape: str, color: str, scale: float) -> bool:
        if category_id not in self.marker_categories:
            return False
        category = self.normalize_category(category_id, name, shape, color, scale)
        return self.replace_marker_data({**self.marker_categories, category_id: category}, self.markers)

    def remove_category(self, category_id: str) -> bool:
        if category_id not in self.marker_categories:
            return False
        previous_layers = self.options["map_layers"]
        layer_key = custom_layer_key(category_id)
        if layer_key in previous_layers:
            self.options["map_layers"] = [group for group in previous_layers if group != layer_key]
        categories = {cid: category for cid, category in self.marker_categories.items() if cid != category_id}
        markers = {mid: marker for mid, marker in self.markers.items() if marker.category_id != category_id}
        if not self.replace_marker_data(categories, markers):
            self.options["map_layers"] = previous_layers
            return False
        if self.options["map_layers"] != previous_layers:
            self.option_changed.emit("map_layers")
        return True

    def add_marker(self, category_id: str, name: str, x: float, y: float,
                   map_id: str = DEFAULT_MAP_ID, *, reveal: bool = False) -> MapMarker | None:
        if category_id not in self.marker_categories:
            return None
        if not all(type(point) in (int, float) and abs(point) <= 100_000 and isfinite(point)
                   for point in (x, y)):
            return None
        if not isinstance(map_id, str) or not map_id:
            return None
        clean_name = name.strip()[:MARKER_NAME_LIMIT] if isinstance(name, str) else ""
        if not clean_name:
            clean_name = self.next_marker_name()
        marker = MapMarker(uuid4().hex, category_id, clean_name, float(x), float(y), map_id)
        previous_layers = self.options["map_layers"]
        layer_key = custom_layer_key(category_id)
        if reveal and layer_key not in previous_layers:
            self.options["map_layers"] = [*previous_layers, layer_key]
        if not self.replace_marker_data(self.marker_categories, {**self.markers, marker.id: marker}):
            self.options["map_layers"] = previous_layers
            return None
        if self.options["map_layers"] != previous_layers:
            self.option_changed.emit("map_layers")
        return marker

    def rename_marker(self, marker_id: str, name: str) -> bool:
        marker = self.markers.get(marker_id)
        if marker is None:
            return False
        clean_name = name.strip()[:MARKER_NAME_LIMIT] if isinstance(name, str) else ""
        if not clean_name:
            clean_name = default_marker_name(
                item.name for mid, item in self.markers.items() if mid != marker_id
            )
        return self.replace_marker_data(
            self.marker_categories, {**self.markers, marker_id: replace(marker, name=clean_name)}
        )

    def remove_markers(self, marker_ids) -> bool:
        ids = set(marker_ids)
        markers = {mid: marker for mid, marker in self.markers.items() if mid not in ids}
        if len(markers) == len(self.markers):
            return True
        return self.replace_marker_data(self.marker_categories, markers)

    def replace_marker_data(self, categories: dict[str, MarkerCategory], markers: dict[str, MapMarker]) -> bool:
        previous_categories, previous_markers = self.marker_categories, self.markers
        self.marker_categories, self.markers = categories, markers
        if self.save():
            self.markers_changed.emit()
            return True
        self.marker_categories, self.markers = previous_categories, previous_markers
        return False

    def toggle_favorite(self, card_id: str) -> None:
        if card_id in self.favorites:
            self.favorites.remove(card_id)
        else:
            self.favorites.add(card_id)
        self.favorites_changed.emit()
        self.save()

    def geometry(self, name: str) -> QByteArray:
        return QByteArray.fromBase64(self.windows.get(name, "").encode("utf-8"))

    def remember_window(self, name: str, geometry: QByteArray) -> None:
        self.windows[name] = bytes(geometry.toBase64()).decode("ascii")

    def save(self) -> bool:
        try:
            write_json(self.path, {
                "favorites": sorted(self.favorites),
                "options": self.options,
                "windows": self.windows,
                "marker_categories": [asdict(category) for category in self.marker_categories.values()],
                "markers": [asdict(marker) for marker in self.markers.values()],
                "translations": self.translations,
                "modules": self.modules,
            })
        except OSError as error:
            logger.error("Could not save %s: %s", self.path, error)
            self.save_failed.emit("本地设置保存失败，请检查用户数据目录的写入权限。")
            return False
        return True
