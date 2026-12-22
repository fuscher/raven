"""Share wiki.gg's request budget across the application's caches."""
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import ceil

from PySide6.QtCore import QTimer, Qt
from PySide6.QtNetwork import QNetworkRequest


class WikiRequests:
    def __init__(self):
        self.queue = deque()
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._next)

    def get(self, cache, request, handler):
        self.queue.append((cache, cache.generation, request, handler))
        if not self.timer.isActive():
            self._next()

    def _next(self):
        while self.queue:
            cache, generation, request, handler = self.queue.popleft()
            if cache.generation != generation:
                continue
            # At most 100 starts/minute, including file downloads.
            self.timer.start(600)
            reply = cache.network.get(request)

            def finished():
                if reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 429:
                    raw = bytes(reply.rawHeader("Retry-After")).decode("ascii", errors="ignore")
                    try:
                        seconds = int(raw)
                    except ValueError:
                        try:
                            seconds = ceil((parsedate_to_datetime(raw) - datetime.now(timezone.utc)).total_seconds())
                        except (TypeError, ValueError, OverflowError):
                            seconds = 5
                    self.timer.start(min(2147483647, max(5000, self.timer.remainingTime(), seconds * 1000)))
                handler(reply, generation)

            reply.finished.connect(finished)
            return
