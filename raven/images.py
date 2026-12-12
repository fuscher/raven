import json
import logging
import re
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from PySide6.QtCore import QFileDevice, QIODevice, QObject, QSaveFile, Signal, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .library import Card

API = "https://huntshowdown.wiki.gg/api.php"
HOST = "huntshowdown.wiki.gg"
USER_AGENT = b"RAVEN/0.1 (+https://github.com/fuscher/raven)"
THUMBNAIL_WIDTH = 240
MAX_BYTES = 2 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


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
    if info.get("mime") != "image/png":
        raise ValueError("Unexpected image type")
    url = info.get("thumburl") or info.get("url")
    parts = urlsplit(url or "")
    if parts.scheme != "https" or parts.hostname != HOST:
        raise ValueError("Unexpected image address")
    return url


def image_stem(card: Card) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", card.id).strip("-")
    return stem[:64] or "card"


def is_png(data: bytes) -> bool:
    return len(data) > len(PNG_SIGNATURE) and data.startswith(PNG_SIGNATURE)


class ImageCache(QObject):
    changed = Signal(str)
    failed = Signal(str, str)

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder
        self.pending: set[str] = set()
        self.errors: dict[str, str] = {}
        self.pixmaps: dict[str, QPixmap] = {}
        self.network = QNetworkAccessManager(self)

    def path(self, card: Card) -> Path:
        return self.folder / f"{image_stem(card)}.png"

    def is_fetching(self, card: Card) -> bool:
        return card.id in self.pending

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

    def _request_info(self, card: Card) -> None:
        request = QNetworkRequest(QUrl(image_info_url(card.wiki_image)))
        request.setRawHeader(b"User-Agent", USER_AGENT)
        request.setTransferTimeout(15000)
        reply = self.network.get(request)
        reply.finished.connect(lambda: self._info_finished(reply, card))

    def _request_image(self, card: Card, url: str) -> None:
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", USER_AGENT)
        request.setTransferTimeout(20000)
        reply = self.network.get(request)
        reply.finished.connect(lambda: self._image_finished(reply, card))

    def _info_finished(self, reply, card: Card) -> None:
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

    def _image_finished(self, reply, card: Card) -> None:
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise OSError(reply.errorString())
            final = urlsplit(reply.url().toString())
            if final.scheme != "https" or final.hostname != HOST:
                raise ValueError("Unexpected image address")
            data = bytes(reply.readAll())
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
