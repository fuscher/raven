import hashlib
import json
import logging
import math
import re
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from PySide6.QtCore import QBuffer, QFileDevice, QIODevice, QObject, QPointF, QSaveFile, Qt, Signal, QUrl
from PySide6.QtGui import (
    QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .library import Card

API = "https://huntshowdown.wiki.gg/api.php"
HOST = "huntshowdown.wiki.gg"
USER_AGENT = b"RAVEN/0.1 (+https://github.com/fuscher/raven)"
THUMBNAIL_WIDTH = 240
MAX_BYTES = 2 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ALLOWED_MIME = ("image/png", "image/jpeg")
MAX_PARALLEL = 4

_LOCAL_ART: dict[str, QPixmap] = {}


def local_pixmap(card: Card) -> QPixmap | None:
    """Original RAVEN artwork for cards that have no wiki image.

    The Leech is documented on the wiki but has no artwork there, so its card
    is illustrated with a drawing made locally instead of third-party art.
    """
    if card.wiki_image or card.id != "leech":
        return None
    pixmap = _LOCAL_ART.get(card.id)
    if pixmap is None:
        pixmap = _paint_leech()
        _LOCAL_ART[card.id] = pixmap
    return pixmap


def _paint_leech() -> QPixmap:
    width, height = 480, 270
    pixmap = QPixmap(width, height)
    pixmap.fill(QColor("#0c1210"))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    backdrop = QLinearGradient(0, 0, 0, height)
    backdrop.setColorAt(0.0, QColor("#152019"))
    backdrop.setColorAt(1.0, QColor("#070a09"))
    painter.fillRect(0, 0, width, height, backdrop)

    # Faint webbing keeps the frame in the Hunt mood without borrowing artwork.
    painter.setPen(QPen(QColor(206, 214, 204, 20), 1.0))
    for y, bend in ((22, 90), (48, 150), (76, 210)):
        web = QPainterPath(QPointF(0, y))
        web.quadTo(width * 0.55, bend, width, y + 44)
        painter.drawPath(web)

    halo = QRadialGradient(width * 0.5, height * 0.6, width * 0.55)
    halo.setColorAt(0.0, QColor(150, 174, 150, 26))
    halo.setColorAt(1.0, QColor(0, 0, 0, 0))
    painter.fillRect(0, 0, width, height, halo)

    vignette = QRadialGradient(width * 0.5, height * 0.5, width * 0.62)
    vignette.setColorAt(0.58, QColor(0, 0, 0, 0))
    vignette.setColorAt(1.0, QColor(0, 0, 0, 170))
    painter.fillRect(0, 0, width, height, vignette)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 140))
    painter.drawEllipse(QPointF(248, 207), 150, 17)

    spine = QPainterPath()
    spine.moveTo(74, 180)
    spine.cubicTo(156, 102, 246, 222, 402, 116)

    steps = 112
    rings = []
    top, bottom = [], []
    for index in range(steps + 1):
        t = index / steps
        point = spine.pointAtPercent(t)
        angle = spine.angleAtPercent(t)
        radians = math.radians(angle)
        nx, ny = -math.sin(radians), math.cos(radians)
        radius = (6.0 + 33.0 * math.sin(math.pi * t) ** 0.6) * (
            1.0 + 0.045 * math.sin(t * math.pi * 11))
        rings.append((point, nx, ny, radius, angle))
        top.append(QPointF(point.x() + nx * radius, point.y() + ny * radius))
        bottom.append(QPointF(point.x() - nx * radius, point.y() - ny * radius))

    body = QPainterPath()
    body.moveTo(top[0])
    for point in top[1:]:
        body.lineTo(point)
    for point in reversed(bottom):
        body.lineTo(point)
    body.closeSubpath()

    skin = QLinearGradient(0, 70, 0, 235)
    skin.setColorAt(0.0, QColor("#7b3d36"))
    skin.setColorAt(0.42, QColor("#542225"))
    skin.setColorAt(1.0, QColor("#1d0b0f"))
    painter.setBrush(skin)
    painter.setPen(QPen(QColor(132, 58, 52, 230), 1.6))
    painter.drawPath(body)

    painter.setPen(QPen(QColor(20, 7, 9, 165), 1.7))
    for index in range(8, steps - 6, 6):
        point, nx, ny, radius, _ = rings[index]
        painter.drawLine(
            QPointF(point.x() - nx * radius, point.y() - ny * radius),
            QPointF(point.x() + nx * radius * 0.62, point.y() + ny * radius * 0.62),
        )

    sheen = QPainterPath()
    for index in range(18, 88):
        point, _nx, _ny, radius, _ = rings[index]
        spot = QPointF(point.x(), point.y() - radius * 0.42)
        if index == 18:
            sheen.moveTo(spot)
        else:
            sheen.lineTo(spot)
    sheen_pen = QPen(QColor(255, 205, 180, 62), 3.0)
    sheen_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(sheen_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(sheen)

    for index, size in ((steps - 3, 11.0), (3, 8.0)):
        point, _nx, _ny, _radius, angle = rings[index]
        painter.save()
        painter.translate(point)
        painter.rotate(angle)
        painter.setPen(QPen(QColor(150, 74, 66, 220), 1.4))
        painter.setBrush(QColor("#2a0f13"))
        painter.drawEllipse(QPointF(0, 0), size, size * 0.72)
        painter.setBrush(QColor("#5d2628"))
        painter.drawEllipse(QPointF(0, 0), size * 0.46, size * 0.34)
        painter.restore()

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(150, 32, 38, 235))
    painter.drawEllipse(QPointF(417, 136), 4.2, 6.0)
    painter.setBrush(QColor(198, 78, 74, 210))
    painter.drawEllipse(QPointF(416, 141), 1.5, 2.2)

    painter.end()
    return pixmap



def image_info_url(wiki_image: str, width: int = THUMBNAIL_WIDTH) -> str:
    query = urlencode(dict(action="query", format="json", formatversion=2,
                           prop="imageinfo", iiprop="url|size|mime",
                           iiurlwidth=width, titles=wiki_image))
    return f"{API}?{query}"


def image_url(data: dict, title: str) -> str:
    """Read the direct thumbnail address from one imageinfo response."""
    try:
        info = data["query"]["pages"][0]["imageinfo"][0]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("No image information") from error
    if info.get("mime") not in ALLOWED_MIME:
        raise ValueError("Unexpected image type")
    url = info.get("thumburl") or info.get("url")
    parts = urlsplit(url or "")
    if parts.scheme != "https" or parts.hostname != HOST:
        raise ValueError("Unexpected image address")
    return url


def image_card_stem(card: Card) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", card.id).strip("-")[:64] or "card"


def image_stem(card: Card) -> str:
    """Keep a cached file tied to the wiki image it was downloaded from."""
    stem = image_card_stem(card)[:52]
    digest = hashlib.sha1(card.wiki_image.encode("utf-8")).hexdigest()[:8]
    return f"{stem}-{digest}"


def is_png(data: bytes) -> bool:
    return len(data) > len(PNG_SIGNATURE) and data.startswith(PNG_SIGNATURE)


def png_bytes(data: bytes) -> bytes:
    """Keep the cache PNG-only even when the wiki serves a JPEG artwork."""
    if is_png(data):
        return data
    image = QImage.fromData(data)
    if image.isNull():
        raise ValueError("Response is not a supported image")
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, "PNG"):
        raise ValueError("Could not convert image to PNG")
    return bytes(buffer.data())


class ImageCache(QObject):
    changed = Signal(str)
    failed = Signal(str, str)
    batch_progress = Signal(str, int, int)
    batch_finished = Signal(str, int, int)

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder
        self.pending: set[str] = set()
        self.queue: list[Card] = []
        self.errors: dict[str, str] = {}
        self.pixmaps: dict[str, QPixmap] = {}
        self.batches: dict[str, dict] = {}
        self.generation = 0
        self.network = QNetworkAccessManager(self)
        self.changed.connect(self._batch_succeeded)
        self.failed.connect(self._batch_failed)

    def set_folder(self, folder: Path) -> None:
        """Switch cache folders and ignore replies that belong to the old one."""
        self.generation += 1
        self.folder = folder
        self.pending.clear()
        self.queue.clear()
        self.errors.clear()
        self.pixmaps.clear()
        self.batches.clear()
        self.changed.emit("")

    def path(self, card: Card) -> Path:
        return self.folder / f"{image_stem(card)}.png"

    def is_fetching(self, card: Card) -> bool:
        return card.id in self.pending

    def is_batching(self, group: str | None = None) -> bool:
        return bool(self.batches) if group is None else group in self.batches

    def cached_count(self, cards: list[Card]) -> int:
        return sum(1 for card in cards if self.has(card))

    def forget_error(self, card: Card) -> None:
        self.errors.pop(card.id, None)

    def pixmap(self, card: Card) -> QPixmap | None:
        if card.id in self.pixmaps:
            return self.pixmaps[card.id]
        try:
            data = self.path(card).read_bytes()
        except OSError:
            return None
        if not is_png(data):
            return None
        pixmap = QPixmap()
        if not pixmap.loadFromData(data, "PNG"):
            return None
        self.pixmaps[card.id] = pixmap
        return pixmap

    def has(self, card: Card) -> bool:
        return self.pixmap(card) is not None

    def request(self, card: Card) -> None:
        if not card.wiki_image or card.id in self.pending:
            return
        if self.has(card):
            self.changed.emit(card.id)
            return
        self.errors.pop(card.id, None)
        self.pending.add(card.id)
        self._request_info(card)

    def request_group(self, cards: list[Card], group: str) -> bool:
        """Cache every card face in one user-triggered batch."""
        if group in self.batches:
            return False
        unique = []
        seen = set()
        for card in cards:
            if card.wiki_image and card.id not in seen:
                seen.add(card.id)
                unique.append(card)
        if not unique:
            return False
        total = len(unique)
        cached = sum(1 for card in unique if self.has(card))
        if cached == total:
            self.batch_progress.emit(group, total, total)
            self.batch_finished.emit(group, total, 0)
            return True
        ids = {card.id for card in unique if not self.has(card)}
        self.batches[group] = dict(ids=ids, total=total, cached=cached, failed=0)
        self.batch_progress.emit(group, cached, total)
        waiting = {card.id for card in self.queue}
        for card in unique:
            if card.id in ids and card.id not in self.pending and card.id not in waiting:
                waiting.add(card.id)
                self.forget_error(card)
                self.queue.append(card)
        self._pump()
        return True

    def _pump(self) -> None:
        """Keep only a few card faces in flight so the wiki is not flooded."""
        while self.queue and len(self.pending) < MAX_PARALLEL:
            card = self.queue.pop(0)
            if card.id in self.pending:
                continue
            self.request(card)

    def _batch_succeeded(self, card_id: str) -> None:
        self._batch_finished_card(card_id, True)

    def _batch_failed(self, card_id: str, message: str) -> None:
        self._batch_finished_card(card_id, False)

    def _batch_finished_card(self, card_id: str, success: bool) -> None:
        for group, state in list(self.batches.items()):
            if card_id not in state["ids"]:
                continue
            state["ids"].discard(card_id)
            state["cached" if success else "failed"] += 1
            self.batch_progress.emit(group, state["cached"] + state["failed"], state["total"])
            if not state["ids"]:
                del self.batches[group]
                self.batch_finished.emit(group, state["cached"], state["failed"])

    def _request_info(self, card: Card) -> None:
        request = QNetworkRequest(QUrl(image_info_url(card.wiki_image)))
        request.setRawHeader(b"User-Agent", USER_AGENT)
        request.setTransferTimeout(15000)
        reply = self.network.get(request)
        generation = self.generation
        reply.finished.connect(lambda: self._info_finished(reply, card, generation))

    def _request_image(self, card: Card, url: str) -> None:
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", USER_AGENT)
        request.setTransferTimeout(20000)
        reply = self.network.get(request)
        generation = self.generation
        reply.finished.connect(lambda: self._image_finished(reply, card, generation))

    def _stale(self, reply, generation: int | None) -> bool:
        if generation is None or generation == self.generation:
            return False
        reply.deleteLater()
        return True

    def _info_finished(self, reply, card: Card, generation: int | None = None) -> None:
        if self._stale(reply, generation):
            return
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise OSError(reply.errorString())
            url = image_url(json.loads(bytes(reply.readAll())), card.wiki_image)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self._fail(card, str(error))
        else:
            self._request_image(card, url)
        finally:
            reply.deleteLater()

    def _image_finished(self, reply, card: Card, generation: int | None = None) -> None:
        if self._stale(reply, generation):
            return
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise OSError(reply.errorString())
            final = urlsplit(reply.url().toString())
            if final.scheme != "https" or final.hostname != HOST:
                raise ValueError("Unexpected image address")
            data = png_bytes(bytes(reply.readAll()))
            if not is_png(data):
                raise ValueError("Response is not a PNG image")
            if len(data) > MAX_BYTES:
                raise ValueError("Image is too large")
            self._write(card, data)
        except (OSError, ValueError) as error:
            self._fail(card, str(error))
        else:
            self.pixmaps.pop(card.id, None)
            self.pending.discard(card.id)
            self.changed.emit(card.id)
            self._pump()
        finally:
            reply.deleteLater()

    def _write(self, card: Card, data: bytes) -> None:
        path = self.path(card)
        path.parent.mkdir(parents=True, exist_ok=True)
        file = QSaveFile(str(path))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(file.errorString())
        if file.write(data) != len(data) or file.error() != QFileDevice.FileError.NoError:
            raise OSError(file.errorString())
        if not file.commit():
            raise OSError(file.errorString())

    def _fail(self, card: Card, message: str) -> None:
        logging.warning("Wiki image %s: %s", card.wiki_image, message)
        self.pending.discard(card.id)
        self.errors[card.id] = message
        self.failed.emit(card.id, message)
        self._pump()
