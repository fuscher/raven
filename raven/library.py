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

logger = logging.getLogger(__name__)
DEFAULT_MAP_ID = "stillwater"
LEGACY_MAP_ID = "ashwater"
MAP_LABEL_LANGUAGES = {"zh": "中文", "bilingual": "中英双语", "en": "英文"}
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
    pins_changed = Signal()
    save_failed = Signal(str)

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.options = dict(theme="copper", topmost=True, show_on_start=False,
                            auto_cache=True, map_id=DEFAULT_MAP_ID,
                            overlay_auto_map=True, overlay_key_mode="toggle",
                            cache_dir="", map_layers=["Compounds"], map_label_language="zh",
                            update_last_check_at=0.0, update_etag="", update_manifest_cache="",
                            update_skipped_version="",
                            **HUNT_SHORTCUTS)
        self.modules = default_modules()
        self.favorites: set[str] = set()
        self.windows: dict[str, str] = {}
        self.pins: dict[str, MapPin] = {}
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
                (name, value) for name, value in windows.items() if isinstance(value, str)
            )
        pins = data.get("pins")
        if isinstance(pins, list):
            for entry in pins:
                pin = MapPin.from_json(entry)
                if pin is not None:
                    self.pins[pin.id] = pin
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

    def add_pin(self, name: str, x: float, y: float, map_id: str = DEFAULT_MAP_ID, *, reveal: bool = False) -> None:
        pin = MapPin(uuid4().hex, name, x, y, map_id)
        previous = self.options["map_layers"]
        if reveal and "personal" not in previous:
            self.options["map_layers"] = [*previous, "personal"]
        if not self.replace_pins({**self.pins, pin.id: pin}):
            self.options["map_layers"] = previous
        elif self.options["map_layers"] != previous:
            self.option_changed.emit("map_layers")

    def rename_pin(self, pin_id: str, name: str) -> None:
        pin = self.pins[pin_id]
        self.replace_pins({**self.pins, pin_id: replace(pin, name=name)})

    def remove_pin(self, pin_id: str) -> None:
        pins = self.pins.copy()
        del pins[pin_id]
        self.replace_pins(pins)

    def replace_pins(self, pins: dict[str, MapPin]) -> bool:
        previous = self.pins
        self.pins = pins
        if self.save():
            self.pins_changed.emit()
            return True
        self.pins = previous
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
                "pins": [asdict(pin) for pin in self.pins.values()],
                "translations": self.translations,
                "modules": self.modules,
            })
        except OSError as error:
            logger.error("Could not save %s: %s", self.path, error)
            self.save_failed.emit("本地设置保存失败，请检查用户数据目录的写入权限。")
            return False
        return True
