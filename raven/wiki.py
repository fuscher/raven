import json
import logging
import re
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlencode

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .wiki_requests import WikiRequests
from .library import Card, write_json

API = "https://huntshowdown.wiki.gg/api.php"
TITLES_PER_REQUEST = 20


def introduction(raw: str) -> str:
    """Read a dedicated description when present, or use the page lead."""
    description = re.search(r"(?im)^==[ \t]*Description[ \t]*==[ \t]*$", raw)
    start = description.end() if description else 0
    lead = re.split(r"(?m)^==", raw[start:], maxsplit=1)[0]
    lead = plain_wiki_text(lead)
    lines = []
    for line in lead.splitlines():
        line = re.sub(r" +([.,)])", r"\1", " ".join(line.split()))
        if not line:
            continue
        if line.startswith(("*", "#", "|", "{", "[")) or "???" in line:
            break
        if len(lines) >= 2 or (lines and (len(lines[0]) > 320 or line.endswith(":"))):
            break
        lines.append(line)
    result = "\n\n".join(lines)
    if len(result) < 12 or any(tag in result for tag in ("{{", "}}", "[[", "]]")):
        raise ValueError("No usable introduction")
    return result if len(result) <= 900 else result[:900].rsplit(" ", 1)[0] + "…"


def plain_wiki_text(lead: str) -> str:
    lead = re.sub(r"(?m)^[ \t]*\[\[[^|\]\n]+\|[ \t]*←[^\]\n]*\]\][ \t]*$", "", lead)
    lead = re.sub(r"(?im)^[ \t]*\{\{(?:Display[ _]Title|See[ _]Also)\|[^\n]*\}\}[ \t]*$", "", lead)
    lead = re.sub(r"(?im)^\s*\[\[(?:File|Image):.*$", "", lead)
    lead = re.sub(r"(?i)\{\{Ammo[ _]Icon\|[^{}\n]*\}\}", "", lead)
    lead = lead.replace("{{Hunt}}", "Hunt: Showdown 1896")
    lead = lead.replace("{{XP}}", "XP")
    for _ in range(5):
        lead = re.sub(r"\{\{([^{}]*)\}\}", lambda m: (
            m[1].split("|")[1] if "|" in m[1] and "\n" not in m[1] and "=" not in m[1].split("|")[1]
            else ""), lead)
    lead = re.sub(r"\[\[(?:[^|\]]+\|)?([^\]]+)\]\]", r"\1", lead)
    return unescape(re.sub(r"<[^>]*>", " ", lead).replace("''", ""))


def ammo_introduction(raw: str, heading: str) -> str:
    # The Ammo page uses one heading per ammo type, and most effects are in lists.
    sections = re.split(r"(?m)^={2,5}[ \t]*(.+?)[ \t]*={2,5}[ \t]*$", raw)
    for title, content in zip(sections[1::2], sections[2::2]):
        title = re.sub(r"(?i)\{\{Ammo[ _]Icon\|.*?\}\}", "", title).strip()
        if title == heading:
            lines = []
            for value in plain_wiki_text(content).splitlines():
                line = " ".join(value.split())
                if line.startswith(("* ", "Only used", "Revive Compact Bolt ammo was removed")):
                    lines.append(line)
            if lines:
                return "\n".join(lines)
            break
    raise ValueError(f"No ammo description for {heading}")


def extract(data: dict, cards: list[Card]) -> dict:
    pages = {p["title"]: p for p in data["query"]["pages"]}
    items = {}
    for card in cards:
        rev = pages[card.wiki_page]["revisions"][0]
        raw = rev["slots"]["main"]["content"]
        items[card.wiki_key] = {
            "revision": rev["revid"],
            "text": ammo_introduction(raw, card.english_name) if card.section == "弹药" else introduction(raw),
        }
    return {"updated": datetime.now().isoformat(timespec="minutes"), "items": items}


def validate(data: dict, cards: list[Card]):
    datetime.fromisoformat(data["updated"])
    for card in cards:
        item = data["items"][card.wiki_key]
        if (type(item["revision"]) is not int or item["revision"] <= 0
                or not isinstance(item["text"], str) or not 12 <= len(item["text"]) <= 900):
            raise ValueError("Invalid cached entry")


class WikiCache(QObject):
    changed = Signal()

    def __init__(self, folder: Path, cards: list[Card], *, requests=None):
        super().__init__()
        self.folder = folder
        self.groups = {}
        for card in cards:
            self.groups.setdefault(card.section, []).append(card)
        self.saved = {}
        self.failed = set()
        self.queue = []
        self.pending_items = {}
        self.requests = requests if requests is not None else WikiRequests()
        self.network = QNetworkAccessManager(self)
        self.generation = 0
        self._load()

    def _load(self) -> None:
        for section, group in self.groups.items():
            try:
                data = json.loads(self.path(section).read_text(encoding="utf-8"))
                validate(data, group)
                self.saved[section] = data
            except (OSError, KeyError, TypeError, ValueError):
                continue
        self.legacy_traits = {}
        if "猎人特质" in self.groups and "猎人特质" not in self.saved:
            try:
                legacy = json.loads(self.path("常用特质").read_text(encoding="utf-8"))
                old_cards = [card for card in self.groups["猎人特质"] if card.wiki_page in legacy["items"]]
                validate(legacy, old_cards)
                self.legacy_traits = {card.wiki_page: legacy["items"][card.wiki_page] for card in old_cards}
            except (OSError, KeyError, TypeError, ValueError):
                pass

    def set_folder(self, folder: Path) -> None:
        """Read cached sections from a new folder without moving old files."""
        self.generation += 1
        self.folder = folder
        self.saved.clear()
        self.legacy_traits.clear()
        self.failed.clear()
        self.queue.clear()
        self.pending_items.clear()
        self._load()
        self.changed.emit()

    def path(self, section):
        return self.folder / f"{section}.json"

    def cached_item(self, card):
        data = self.saved.get(card.section)
        if data:
            return data["items"].get(card.wiki_key)
        if card.section == "猎人特质":
            return self.legacy_traits.get(card.wiki_page)
        return None

    def start(self, sections):
        if self.queue:
            return
        self.queue = list(dict.fromkeys(sections))
        self.failed.difference_update(self.queue)
        if self.queue:
            self.changed.emit()
            self._next()

    def _next(self):
        titles = "|".join(dict.fromkeys(card.wiki_page for card in self._batch()))
        query = urlencode(dict(action="query", format="json", formatversion=2, prop="revisions",
                               rvprop="ids|content", rvslots="main", titles=titles))
        request = QNetworkRequest(QUrl(f"{API}?{query}"))
        request.setRawHeader(b"User-Agent", b"RAVEN/0.1 (+https://github.com/fuscher/raven)")
        request.setTransferTimeout(15000)
        self.requests.get(self, request, self._finish)

    def _batch(self):
        batch = []
        titles = set()
        for card in self.groups[self.queue[0]][len(self.pending_items):]:
            if len(titles) == TITLES_PER_REQUEST and card.wiki_page not in titles:
                break
            batch.append(card)
            titles.add(card.wiki_page)
        return batch

    def _finish(self, reply, generation: int | None = None):
        if generation is not None and generation != self.generation:
            reply.deleteLater()
            return
        section = self.queue[0]
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise OSError(reply.errorString())
            batch = self._batch()
            data = extract(json.loads(bytes(reply.readAll())), batch)
            validate(data, batch)
            self.pending_items.update(data["items"])
            if len(self.pending_items) < len(self.groups[section]):
                QTimer.singleShot(600, lambda: self._next() if self.queue and generation == self.generation else None)
                return
            data["items"] = self.pending_items
            write_json(self.path(section), data)
            self.saved[section] = data
        except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError) as error:
            logging.warning("Wiki %s: %s", section, error)
            self.failed.add(section)
            if reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) in (403, 429):
                self.failed.update(self.queue[1:])
                del self.queue[1:]
        finally:
            reply.deleteLater()
        self.queue.pop(0)
        self.pending_items = {}
        self.changed.emit()
        if self.queue:
            QTimer.singleShot(600, lambda: self._next() if self.queue and generation == self.generation else None)
