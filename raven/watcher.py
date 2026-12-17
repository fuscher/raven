"""截图目录监听：只读取文件名与文件元数据，从不打开 PNG 内容。"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal


DEFAULT_SCREENSHOT_DIR = (
    Path(os.path.expanduser("~")) / "Documents" / "Escape from Tarkov" / "Screenshots"
)
RETRY_INTERVAL_MS = 5000


@dataclass(frozen=True)
class ScreenshotFile:
    path: Path
    name: str
    mtime: float


def default_screenshot_directory() -> Path:
    return DEFAULT_SCREENSHOT_DIR


class ScreenshotWatcher(QObject):
    discovered = Signal(object)
    availability_changed = Signal(bool)

    def __init__(
        self,
        directory: Path,
        *,
        poll_ms: int = 500,
        stability_ms: int = 200,
        retry_ms: int = RETRY_INTERVAL_MS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.directory = Path(directory)
        self.poll_ms = poll_ms
        self.stability_ms = stability_ms
        self.retry_ms = retry_ms
        self._running = False
        self._available: bool | None = None
        self._seen: dict[tuple[str, int], None] = {}
        self._pending: dict[tuple[str, int], list[int | float]] = {}
        self._fs_watcher = QFileSystemWatcher(self)
        self._fs_watcher.directoryChanged.connect(self._on_directory_changed)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(poll_ms)
        self._poll_timer.timeout.connect(self.scan)
        self._retry_timer = QTimer(self)
        self._retry_timer.setInterval(retry_ms)
        self._retry_timer.timeout.connect(self._retry)

    @property
    def available(self) -> bool:
        return bool(self._available)

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._seen.clear()
        self._pending.clear()
        if self._directory_ok():
            self._mark_available(True)
            self._watch_directory()
            self._baseline()
            self._poll_timer.start()
        else:
            self._mark_available(False)
            self._retry_timer.start()

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._poll_timer.stop()
        self._retry_timer.stop()
        self._unwatch_directory()
        self._seen.clear()
        self._pending.clear()

    def _directory_ok(self) -> bool:
        try:
            return self.directory.is_dir()
        except OSError:
            return False

    def _mark_available(self, available: bool) -> None:
        if self._available == available:
            return
        self._available = available
        self.availability_changed.emit(available)

    def _watch_directory(self) -> None:
        path = str(self.directory)
        if path not in self._fs_watcher.directories():
            self._fs_watcher.addPath(path)

    def _unwatch_directory(self) -> None:
        paths = self._fs_watcher.directories()
        if paths:
            self._fs_watcher.removePaths(paths)

    def _on_directory_changed(self, _path: str) -> None:
        if self._running:
            self.scan()

    def _retry(self) -> None:
        if not self._running:
            return
        if not self._directory_ok():
            return
        self._retry_timer.stop()
        self._mark_available(True)
        self._watch_directory()
        self._baseline()
        self._poll_timer.start()

    def _entries(self) -> dict[tuple[str, int], tuple[Path, str, int, float]]:
        result: dict[tuple[str, int], tuple[Path, str, int, float]] = {}
        try:
            with os.scandir(self.directory) as iterator:
                for entry in iterator:
                    if not entry.name.lower().endswith(".png"):
                        continue
                    try:
                        stat = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if not os.path.isfile(entry.path):
                        continue
                    key = (os.path.normcase(os.path.abspath(entry.path)), stat.st_mtime_ns)
                    result[key] = (Path(entry.path), entry.name, stat.st_size, stat.st_mtime)
        except OSError:
            return {}
        return result

    def _baseline(self) -> None:
        self._pending.clear()
        self._seen = {key: None for key in self._entries()}

    def scan(self, now: float | None = None) -> None:
        if not self._running:
            return
        if not self._directory_ok():
            self._lost_directory()
            return
        current = time.monotonic() if now is None else now
        entries = self._entries()
        ready: list[ScreenshotFile] = []
        for key, (path, name, size, mtime) in entries.items():
            if key in self._seen:
                continue
            pending = self._pending.get(key)
            if pending is None:
                self._pending[key] = [size, current, 0]
                continue
            if pending[0] != size:
                self._pending[key] = [size, current, 0]
                continue
            pending[2] = int(pending[2]) + 1
            if int(pending[2]) >= 2 and (current - float(pending[1])) * 1000.0 >= self.stability_ms:
                del self._pending[key]
                self._seen[key] = None
                ready.append(ScreenshotFile(path=path, name=name, mtime=mtime))
        for key in list(self._pending):
            if key not in entries:
                del self._pending[key]
        ready.sort(key=lambda item: item.mtime)
        for item in ready:
            self.discovered.emit(item)

    def _lost_directory(self) -> None:
        self._poll_timer.stop()
        self._unwatch_directory()
        self._pending.clear()
        self._mark_available(False)
        if self._running:
            self._retry_timer.start()
