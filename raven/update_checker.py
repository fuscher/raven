"""Small, asynchronous release check for the desktop application."""

import json
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from . import __version__

UPDATE_MANIFEST_URL = "https://raw.githubusercontent.com/fuscher/raven/main/update.json"
CHECK_INTERVAL_SECONDS = 24 * 60 * 60
AUTO_CHECK_DELAY_MS = 8000
ALLOWED_DOWNLOAD_HOSTS = {"github.com", "www.github.com"}
_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?$")


class VersionError(ValueError):
    """Raised when a release version is not in the supported format."""


def parse_version(value: str) -> tuple[int, int, int, int, int]:
    """Return a comparable tuple for simple semantic beta versions."""
    if not isinstance(value, str):
        raise VersionError("version must be a string")
    match = _VERSION.fullmatch(value.strip())
    if not match:
        raise VersionError(f"unsupported version: {value!r}")
    major, minor, patch, stage, number = match.groups()
    # Stable is later than alpha, beta, and release candidate.
    stage_rank = {"a": 0, "b": 1, "rc": 2, None: 3}[stage]
    return int(major), int(minor), int(patch), stage_rank, int(number or 0)


def compare_versions(left: str, right: str) -> int:
    """Compare two supported versions and return -1, 0, or 1."""
    a, b = parse_version(left), parse_version(right)
    return (a > b) - (a < b)


def should_suppress_update(version: str, skipped_version: str, *, manual: bool) -> bool:
    """Suppress only a matching skipped version during background checks."""
    return not manual and bool(skipped_version) and version == skipped_version


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    release_page: str
    notes: tuple[str, ...]
    published_at: str = ""
    download_url: str = ""
    download_size: int | None = None
    sha256: str = ""

    @classmethod
    def from_manifest(cls, data: object) -> "UpdateInfo":
        if not isinstance(data, dict) or data.get("schema") != 1:
            raise ValueError("unsupported update manifest")
        version = data.get("version")
        parse_version(version)
        release_page = data.get("release_page")
        if not isinstance(release_page, str) or not _is_github_url(release_page):
            raise ValueError("invalid release page")
        notes = data.get("notes", [])
        if not isinstance(notes, list) or not all(isinstance(item, str) for item in notes):
            raise ValueError("invalid release notes")
        # b1 reads only "download" and would replace the entire EXE directory.
        # Never offer it a binary. Only managed Hunt builds use this field.
        download = data.get("hunt_portable", {})
        if not isinstance(download, dict):
            raise ValueError("invalid download information")
        download_url = download.get("url", "")
        if not isinstance(download_url, str) or (download_url and not _is_github_url(download_url)):
            raise ValueError("invalid download URL")
        size = download.get("size")
        if size is not None and (type(size) is not int or size < 0):
            raise ValueError("invalid download size")
        sha256 = download.get("sha256", "")
        if not isinstance(sha256, str) or (sha256 and not re.fullmatch(r"[0-9a-fA-F]{64}", sha256)):
            raise ValueError("invalid download checksum")
        return cls(version, release_page, tuple(notes[:20]), str(data.get("published_at", "")),
                   download_url, size, sha256.lower())


def _is_github_url(value: str) -> bool:
    parts = urlsplit(value)
    return parts.scheme == "https" and parts.hostname in ALLOWED_DOWNLOAD_HOSTS


class UpdateChecker(QObject):
    """Fetch and validate one update manifest without blocking the UI."""

    update_available = Signal(object)
    up_to_date = Signal(str)
    failed = Signal(str)
    metadata_changed = Signal(float, str, str)

    def __init__(self, parent=None, *, manifest_url: str = UPDATE_MANIFEST_URL,
                 current_version: str = __version__, last_check_at: float = 0.0,
                 etag: str = "", manifest_cache: str = "", clock=time.time):
        super().__init__(parent)
        self.network = QNetworkAccessManager(self)
        self.manifest_url = manifest_url
        self.current_version = current_version
        self.last_check_at = float(last_check_at or 0)
        self.etag = etag if isinstance(etag, str) else ""
        self.manifest_cache = manifest_cache if isinstance(manifest_cache, str) else ""
        self.clock = clock
        self._reply = None

    def can_check(self, *, now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        return now - self.last_check_at >= CHECK_INTERVAL_SECONDS

    def check(self, *, force: bool = False, now: float | None = None) -> bool:
        if self._reply is not None:
            return False
        now = self.clock() if now is None else now
        if not force and not self.can_check(now=now):
            return False
        request = QNetworkRequest(QUrl(self.manifest_url))
        request.setRawHeader(b"Accept", b"application/json")
        request.setRawHeader(b"User-Agent", f"RAVEN/{self.current_version}".encode("ascii"))
        if self.etag:
            request.setRawHeader(b"If-None-Match", self.etag.encode("ascii", errors="ignore"))
        try:
            request.setTransferTimeout(5000)
        except AttributeError:
            pass
        self._reply = self.network.get(request)
        self._reply.finished.connect(self._finished)
        self._request_started_at = now
        return True

    def _finished(self) -> None:
        reply = self._reply
        self._reply = None
        if reply is None:
            return
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.failed.emit(reply.errorString() or "无法连接更新服务器")
                return
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            if status == 304:
                if not self.manifest_cache:
                    raise ValueError("服务器返回 304，但本地没有更新清单缓存")
                raw = self.manifest_cache.encode("utf-8")
            else:
                raw = bytes(reply.readAll())
                if len(raw) > 256 * 1024:
                    raise ValueError("update manifest is too large")
            manifest = json.loads(raw.decode("utf-8"))
            info = UpdateInfo.from_manifest(manifest)
            now = self.clock()
            etag = bytes(reply.rawHeader("ETag")).decode("ascii", errors="ignore") or self.etag
            self.last_check_at = now
            self.etag = etag
            self.manifest_cache = raw.decode("utf-8")
            self.metadata_changed.emit(now, etag, self.manifest_cache)
            if compare_versions(info.version, self.current_version) > 0:
                self.update_available.emit(info)
            else:
                self.up_to_date.emit(self.current_version)
        except (UnicodeError, ValueError, json.JSONDecodeError) as error:
            self.failed.emit(f"更新清单无效：{error}")
        finally:
            reply.deleteLater()
