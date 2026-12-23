import html
import json
import logging
import re
from datetime import datetime, timezone
from functools import cache
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlencode, urlsplit

from PySide6.QtCore import QFileDevice, QIODevice, QObject, QRectF, QSaveFile, Qt, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .wiki_requests import WikiRequests
from . import DATA_DIR
from .library import write_json
from .map_signature import VERSION, REGION, build_template, valid_blocks

API = "https://huntshowdown.wiki.gg/api.php"
HOST = "huntshowdown.wiki.gg"
USER_AGENT = b"RAVEN/0.1 (+https://github.com/fuscher/raven)"
MAP_PAGE = "Map:Stillwater_Bayou"
MAP_FILE = "File:Map Stillwater Bayou Blank.png"
MAP_SOURCE = "https://huntshowdown.wiki.gg/wiki/Map:Stillwater_Bayou"


class MapDefinition(NamedTuple):
    name: str
    wiki_title: str
    wiki_image: str
    reference_slug: str


MAP_DEFINITIONS = {
    "stillwater": MapDefinition("静水河口", "Stillwater Bayou", "Stillwater Bayou", "stillwater-bayou"),
    "lawson": MapDefinition("劳森三角洲", "Lawson Delta", "Lawson Delta", "lawson-delta"),
    "desalle": MapDefinition("德萨莱", "DeSalle", "DeSalle", "desalle"),
    "mammon": MapDefinition("玛门峡谷", "Mammon's Gulch", "Mammons Gulch", "mammons-gulch"),
}
REFERENCE_LAYERS = {
    "Rotjaw_Spawns": "wildTarget",
    "Hellborn_Spawns": "wildTarget",
    "Cash_Registers": "cashRegister",
    "Workbenches": "workbench",
    "Supply_Points": "supply",
    "Compounds": "compound",
    "Boss_Lairs": "lair",
    "Extraction_Points": "extraction",
    "Spawn_Points": "spawn",
    "Towers": "tower",
    "Beetle_Spawns": "beetle",
}
LOCAL_GROUPS = frozenset({"Christmas_Crates"})
# Local Christmas crates replace the Wiki's seasonal tree layer. Wiki tower
# markers remain available when no local tower layer is supplied.
WIKI_TOWER_GROUPS = ("Watch_Tower", "Hunting_Tower")
# Wiki DataMaps still carries event-only locations from events that have ended
# (Desolation's Wake through Road to Hell).  Those markers are not present in
# live matches and events do not rerun, so do not surface them in the legend.
WIKI_RETIRED_GROUPS = frozenset({"Event_Spawns", "DT_Spawns", "RtH_Spawns"})
LOCAL_POINTS_FILE = "christmas_crates.json"

# DataMaps stores every marker in a 1000 x 1000 coordinate space.
WIKI_BOUNDS = QRectF(0, 0, 1000, 1000)
CACHE_NAME = "stillwater"
MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_MARKERS = 5000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
TAG_PATTERN = re.compile(r"<[^>]+>")
SPACE_PATTERN = re.compile(r"\s+")
ARTICLE_PATTERN = re.compile(r"^[A-Za-z0-9 _/().,&+-]+$")

# The legend is ours: colors and shapes are redrawn instead of copying wiki icons.
GROUP_STYLES = {
    "Compounds": ("据点", "#e4572e", "diamond"),
    "Boss_Lairs": ("首领巢穴", "#c0392b", "triangle"),
    "Rotjaw_Spawns": ("腐鳄", "#61bd89", "diamond"),
    "Hellborn_Spawns": ("地狱火", "#ff9057", "triangle"),
    "Spawn_Points": ("出生点", "#d9b44a", "circle"),
    "Extraction_Points": ("撤离点", "#3f9c6b", "square"),
    "Watch_Tower": ("瞭望塔", "#4169e1", "circle"),
    "Hunting_Tower": ("狩猎塔", "#00a8a8", "circle"),
    "Arsenals": ("军械库", "#d4a017", "circle"),
    "Beetle_Spawns": ("甲虫巢穴", "#7a9e3a", "circle"),
    "Brute_Spawns": ("蛮兽刷新点", "#8b4513", "circle"),
    "Easter_Eggs": ("彩蛋", "#ff7f50", "circle"),
    "Cash_Registers": ("收银机", "#f3c557", "square"),
    "Workbenches": ("工作台", "#c295f0", "diamond"),
    "Supply_Points": ("补给点", "#73c5e8", "square"),
    "Towers": ("塔楼", "#64a4dc", "circle"),
    "Christmas_Crates": ("圣诞货箱", "#e63946", "circle"),
}


def group_style(group: str) -> tuple[str, str, str]:
    name, color, shape = GROUP_STYLES.get(group, (group.replace("_", " "), "#9aa79c", "circle"))
    return name, color, shape


def api_url(**params) -> str:
    return f"{API}?{urlencode(params)}"


def map_info_url(page: str = MAP_PAGE) -> str:
    return api_url(action="query", format="json", formatversion=2, prop="info", titles=page)


def markers_url(pageid: int, revision: int) -> str:
    return api_url(action="queryDataMap", format="json", pageid=pageid, revid=revision)


def background_info_url(file: str = MAP_FILE) -> str:
    return api_url(action="query", format="json", formatversion=2, prop="imageinfo",
                   iiprop="url|size|mime", titles=file)


def clean_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = SPACE_PATTERN.sub(" ", TAG_PATTERN.sub(" ", html.unescape(value))).strip()
    return text[:limit]


def clean_article(value: object) -> str:
    if not isinstance(value, str):
        return ""
    article = value.strip()
    if not article or len(article) > 200 or ".." in article or not ARTICLE_PATTERN.match(article):
        return ""
    return article


def map_identity(data: object) -> tuple[int, int]:
    try:
        page = data["query"]["pages"][0]
        pageid, revision = page["pageid"], page["lastrevid"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("No map page information") from error
    if page.get("missing") or not isinstance(pageid, int) or not isinstance(revision, int):
        raise ValueError("No map page information")
    return pageid, revision


def parse_markers(data: object) -> tuple[int, dict[str, list[list]]]:
    try:
        query = data["query"]
        revision, raw = query["revisionId"], query["markers"]
    except (KeyError, TypeError) as error:
        raise ValueError("No marker data") from error
    if not isinstance(revision, int) or not isinstance(raw, dict):
        raise ValueError("No marker data")
    markers: dict[str, list[list]] = {}
    total = 0
    for group, entries in raw.items():
        if not isinstance(group, str) or not group or len(group) > 80 or not isinstance(entries, list):
            raise ValueError("Malformed marker group")
        normalized = []
        for entry in entries:
            if not isinstance(entry, list) or len(entry) < 2:
                raise ValueError("Malformed marker")
            x, y = entry[0], entry[1]
            if not all(type(point) in (int, float) and 0 <= point <= 1000 for point in (x, y)):
                raise ValueError("Malformed marker position")
            properties = entry[2] if len(entry) > 2 and isinstance(entry[2], dict) else {}
            details = {}
            label = clean_text(properties.get("label"), 120)
            desc = clean_text(properties.get("desc"), 400)
            article = clean_article(properties.get("article"))
            if label:
                details["label"] = label
            if desc:
                details["desc"] = desc
            if article:
                details["article"] = article
            normalized.append([x, y, details] if details else [x, y])
            total += 1
            if total > MAX_MARKERS:
                raise ValueError("Too many markers")
        markers[group] = normalized
    return revision, markers


@cache
def load_reference_points(map_id: str = CACHE_NAME) -> tuple[str, dict[str, list[list]]]:
    path = DATA_DIR / f"{map_id}_points.json"
    if not path.is_file():
        return "", {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["map_id"] != map_id:
            raise ValueError("Unexpected reference map")
        version = data.get("reference_version", data.get("source_version", ""))
        if not isinstance(version, str):
            raise ValueError("Invalid reference version")
        _, markers = parse_markers({"query": {"revisionId": 0, "markers": data["markers"]}})
        return version, markers
    except (OSError, KeyError, TypeError, ValueError) as error:
        logging.warning("%s reference points: %s", map_id, error)
        return "", {}


@cache
def load_local_points(map_id: str = CACHE_NAME) -> dict[str, list[list]]:
    path = DATA_DIR / LOCAL_POINTS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != 1:
            raise ValueError("Unknown local marker file")
        maps = data.get("maps")
        if not isinstance(maps, dict):
            raise ValueError("Missing local marker maps")
        groups = maps.get(map_id, {})
        if not isinstance(groups, dict):
            raise ValueError("Malformed local markers")
        _, markers = parse_markers({"query": {"revisionId": 1, "markers": groups}})
        return markers
    except (OSError, AttributeError, TypeError, ValueError) as error:
        logging.warning("%s local points: %s", map_id, error)
        return {}


def reference_map_url(map_id: str) -> str:
    return f"https://beforethehunt.com/en/map/{MAP_DEFINITIONS[map_id].reference_slug}"


def background_info(data: object) -> tuple[str, int, int]:
    try:
        info = data["query"]["pages"][0]["imageinfo"][0]
        url, width, height = info["url"], info["width"], info["height"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("No background image information") from error
    parts = urlsplit(url or "")
    if parts.scheme != "https" or parts.hostname != HOST:
        raise ValueError("Unexpected image address")
    if info.get("mime") != "image/png":
        raise ValueError("Unexpected image type")
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError("Unexpected image size")
    return url, width, height


def is_png(data: bytes) -> bool:
    return len(data) > len(PNG_SIGNATURE) and data.startswith(PNG_SIGNATURE)


class WikiMapCache(QObject):
    """Runtime-only cache of the wiki's base map and marker set.

    Nothing is downloaded until the user presses the cache button, and the
    files stay in the user's config directory. Callers never send queries,
    pins, or favorites to the wiki.
    """

    changed = Signal()
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, folder: Path, map_id: str = CACHE_NAME, *, requests=None):
        super().__init__()
        self.folder = folder
        self.map_id = map_id
        definition = MAP_DEFINITIONS[map_id]
        self.page = f"Map:{definition.wiki_title.replace(' ', '_')}"
        self.source_url = f"https://{HOST}/wiki/{self.page}"
        self.background_file = f"File:Map {definition.wiki_image} Blank.png"
        self.other_maps: dict[str, WikiMapCache] = {}
        self.requests = requests if requests is not None else WikiRequests()
        self.network = QNetworkAccessManager(self)
        self.pending = False
        self.error = ""
        self.data: dict | None = None
        self.pixmap: QPixmap | None = None
        self._scaled: tuple[int, QPixmap] | None = None
        self._pageid = 0
        self._staged: dict | None = None
        self.signature_source = None
        self.signature_memory_only = False
        self._signature_warning = False
        self.generation = 0
        self.load()

    def for_map(self, map_id: str) -> "WikiMapCache":
        if map_id == self.map_id:
            return self
        if map_id not in self.other_maps:
            child = WikiMapCache(self.folder, map_id, requests=self.requests)
            child.setParent(self)
            self.other_maps[map_id] = child
        return self.other_maps[map_id]

    def any_pending(self) -> bool:
        return self.pending or any(child.pending for child in self.other_maps.values())

    @staticmethod
    def filenames() -> tuple[str, ...]:
        return tuple(name for map_id in MAP_DEFINITIONS
                     for name in (f"{map_id}.json", f"{map_id}-map.png", f"{map_id}-signature.json"))

    @property
    def loaded(self) -> bool:
        return self.data is not None and self.pixmap is not None

    @property
    def markers(self) -> dict[str, list[list]]:
        markers = self.data.get("markers") if self.data else None
        return markers if isinstance(markers, dict) else {}

    @property
    def has_wiki_markers(self) -> bool:
        return any(self.markers.values())

    @property
    def primary_groups(self) -> set[str]:
        return {group for group, entries in load_reference_points(self.map_id)[1].items() if entries}

    @property
    def reference_markers(self) -> dict[str, list[list]]:
        if not self.loaded:
            return {}
        # Prefer maintained local layers. Wiki fills only the remaining groups.
        reference = {group: entries for group, entries in load_reference_points(self.map_id)[1].items()
                     if entries}
        wiki = {group: entries for group, entries in self.markers.items()
                if entries and group not in reference and group not in WIKI_TOWER_GROUPS
                and group != "CC_Spawns" and group not in WIKI_RETIRED_GROUPS}
        if "Towers" not in reference and "Towers" not in wiki:
            towers = [marker for group in WIKI_TOWER_GROUPS for marker in self.markers.get(group, [])]
            if towers:
                wiki["Towers"] = towers
        reference.update(wiki)
        reference.update(load_local_points(self.map_id))
        return reference

    @property
    def reference_version(self) -> str:
        return load_reference_points(self.map_id)[0]

    @property
    def revision(self) -> int | None:
        revision = self.data.get("revision") if self.data else None
        return revision if isinstance(revision, int) else None

    def data_path(self) -> Path:
        return self.folder / f"{self.map_id}.json"

    def image_path(self) -> Path:
        return self.folder / f"{self.map_id}-map.png"

    def signature_path(self):
        return self.folder / f"{self.map_id}-signature.json"

    def source_stamp(self):
        try:
            files = (self.image_path().stat(), self.data_path().stat())
            return [self.revision, *[v for f in files for v in (f.st_size, f.st_mtime_ns)]]
        except OSError:
            return None

    def prepare_signature(self):
        """Called outside the hotkey path, after load or a successful cache refresh."""
        self.signature_memory_only = False
        source = self.source_stamp()
        if not self.loaded or not source or source != self.signature_source:
            return None
        meta = dict(version=VERSION, map_id=self.map_id, source=source, grid=3, cell=8)
        path = self.signature_path()
        try:
            if path.stat().st_size <= 65536:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and all(data.get(k) == v for k, v in meta.items()):
                    region = data["regions"]["A"]
                    if region["rect"] == list(REGION) and valid_blocks(region["blocks"]):
                        return region["blocks"]
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            pass
        blocks = build_template(self.pixmap.toImage())
        if not valid_blocks(blocks):
            return None
        try:
            write_json(path, dict(meta, regions={"A": dict(rect=REGION, blocks=blocks)}))
        except OSError:
            self.signature_memory_only = True
            if not self._signature_warning:
                logging.warning("Using in-memory Hunt signature for %s", self.map_id)
                self._signature_warning = True
        else:
            self._signature_warning = False
        return blocks

    def set_folder(self, folder: Path) -> None:
        """Read map data from a new folder; late replies from the old one are ignored."""
        self.generation += 1
        self.folder = folder
        self.data, self.pixmap, self._scaled = None, None, None
        self._staged = None
        self._pageid = 0
        self.pending = False
        self.error = ""
        self.load()
        for child in self.other_maps.values():
            child.set_folder(folder)
        self.changed.emit()

    def load(self) -> bool:
        try:
            data = json.loads(self.data_path().read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or data.get("schema") != 1
                    or data.get("map_id", CACHE_NAME) != self.map_id):
                raise ValueError("Unknown map cache")
            revision, markers = parse_markers({
                "query": {"revisionId": data.get("revision"), "markers": data.get("markers")}
            })
            pixmap = QPixmap(str(self.image_path()))
            if pixmap.isNull():
                raise ValueError("Unreadable map image")
        except (OSError, ValueError, TypeError):
            self.data, self.pixmap, self._scaled = None, None, None
            return False
        self.data = {**data, "revision": revision, "markers": markers}
        self.pixmap = pixmap
        self.signature_source = self.source_stamp()
        self._scaled = None
        return True

    def scaled(self, size: int) -> QPixmap | None:
        if self.pixmap is None:
            return None
        if self._scaled is None or self._scaled[0] != size:
            image = self.pixmap.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            self._scaled = (size, image)
        return self._scaled[1]

    def request(self) -> None:
        if self.pending:
            return
        self.pending = True
        self.error = ""
        self.progress.emit("正在读取 Wiki 地图页面…")
        self._get(map_info_url(self.page), self._info_finished)

    def _get(self, url: str, handler, timeout: int = 15000) -> None:
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", USER_AGENT)
        request.setTransferTimeout(timeout)
        self.requests.get(self, request, lambda reply, generation: self._dispatch(reply, handler, generation))

    def _dispatch(self, reply, handler, generation: int) -> None:
        if generation != self.generation:
            reply.deleteLater()
            return
        handler(reply)

    def _read_json(self, reply) -> object:
        if reply.error() != QNetworkReply.NetworkError.NoError:
            raise OSError(reply.errorString())
        return json.loads(bytes(reply.readAll()))

    def _info_finished(self, reply) -> None:
        try:
            self._pageid, revision = map_identity(self._read_json(reply))
            self.progress.emit("正在读取标记数据…")
            self._get(markers_url(self._pageid, revision), self._markers_finished)
        except (OSError, ValueError, TypeError) as error:
            self._fail(str(error))
        finally:
            reply.deleteLater()

    def _markers_finished(self, reply) -> None:
        try:
            revision, markers = parse_markers(self._read_json(reply))
            if self.has_wiki_markers and not any(markers.values()):
                raise ValueError("Wiki 本次未返回点位，已保留原地图和点位缓存。")
            self._read_background(revision, markers)
        except (OSError, ValueError, TypeError) as error:
            self._fail(str(error))
        finally:
            reply.deleteLater()

    def _read_background(self, revision: int, markers: dict) -> None:
        self._staged = {"revision": revision, "markers": markers}
        self.progress.emit("正在读取底图信息…")
        self._get(background_info_url(self.background_file), self._background_finished)

    def _background_finished(self, reply) -> None:
        try:
            url, width, height = background_info(self._read_json(reply))
            if self._staged is None:
                raise ValueError("No marker data")
            self._staged.update(url=url, width=width, height=height)
            self.progress.emit("正在下载底图…")
            self._get(url, self._image_finished, timeout=60000)
        except (OSError, ValueError, TypeError) as error:
            self._fail(str(error))
        finally:
            reply.deleteLater()

    def _image_finished(self, reply) -> None:
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise OSError(reply.errorString())
            final = urlsplit(reply.url().toString())
            if final.scheme != "https" or final.hostname != HOST:
                raise ValueError("Unexpected image address")
            data = bytes(reply.readAll())
            if not is_png(data):
                raise ValueError("Response is not a PNG image")
            if len(data) > MAX_IMAGE_BYTES:
                raise ValueError("Image is too large")
            if self._staged is None:
                raise ValueError("No marker data")
            pixmap = QPixmap()
            if not pixmap.loadFromData(data, "PNG"):
                raise ValueError("Unreadable map image")
            self._write(pixmap, data)
        except (OSError, ValueError, TypeError) as error:
            self._fail(str(error))
        else:
            self.pending = False
            self.error = ""
            self._scaled = None
            self.changed.emit()
        finally:
            reply.deleteLater()

    def _write(self, pixmap: QPixmap, data: bytes) -> None:
        assert self._staged is not None
        payload = {
            "schema": 1,
            "map_id": self.map_id,
            "source": self.source_url,
            "revision": self._staged["revision"],
            "fetched": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "background": {
                "file": self.background_file,
                "width": self._staged["width"],
                "height": self._staged["height"],
            },
            "markers": self._staged["markers"],
        }
        self.folder.mkdir(parents=True, exist_ok=True)
        file = QSaveFile(str(self.image_path()))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(file.errorString())
        if file.write(data) != len(data) or file.error() != QFileDevice.FileError.NoError:
            raise OSError(file.errorString())
        if not file.commit():
            raise OSError(file.errorString())
        write_json(self.data_path(), payload)
        self.data, self.pixmap = payload, pixmap
        self.signature_source = self.source_stamp()
        self._staged = None

    def _fail(self, message: str) -> None:
        logging.warning("Wiki map cache: %s", message)
        self.pending = False
        self._staged = None
        self.error = message
        self.failed.emit(message)
