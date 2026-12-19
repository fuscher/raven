"""One cancellable, bounded recognition request per game map opening."""
import logging
from enum import StrEnum
from time import monotonic, perf_counter

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication

from .hotkey import auto_map_active
from .hunt_foreground import HuntForeground
from .map_recognition import InterfaceEvidence, recognize
from .wiki_map import MAP_DEFINITIONS


def cursor_screen():
    return QApplication.screenAt(QCursor.pos())


class MapState(StrEnum):
    CLOSED = "idle"
    DETECTING = "waiting"
    VISIBLE = "visible"
    SUSPENDED = "suspended"
    UNRECOGNIZED = "miss"


class MapOverlayController(QObject):
    status = Signal(str)
    slots_ms = (50, 100, 180)

    def __init__(self, page, *, foreground=None, clock=monotonic, screen=cursor_screen,
                 matcher=recognize):
        super().__init__(page)
        self.page = page
        page.auto_controller = self
        self.options = page.preferences.options
        self.clock, self.screen, self.matcher = clock, screen, matcher
        self.foreground = foreground or HuntForeground(self)
        self.foreground.changed.connect(self.focus_changed, Qt.QueuedConnection)
        self.enabled = False
        self.active = False
        self.state = MapState.CLOSED
        self.receiver = None
        self.request_id = 0
        self.diagnostics = None
        self.trace = None
        self.memory_only = set()
        self.wheel_unavailable = False
        self.templates = {}
        self.sources = {}
        self.caches = {}
        self.timer = None
        self.prepare = QTimer(self)
        self.prepare.setSingleShot(True)
        self.prepare.timeout.connect(self.prepare_next)
        self.queue = []
        page.preferences.option_changed.connect(self.option_changed)
        app = QApplication.instance()
        app.screenRemoved.connect(self.cancel)
        app.screenAdded.connect(self.screen_added)
        for display in app.screens():
            display.geometryChanged.connect(self.cancel)

    def bind_input(self, receiver):
        self.receiver = receiver
        receiver.on_release = self.release
        receiver.on_escape = self.escape if self.enabled else None

    def shortcut_ready(self):
        return self.receiver is None or self.receiver.watches_key(self.options["overlay_hotkey"])

    def screen_added(self, screen):
        self.cancel()
        screen.geometryChanged.connect(self.cancel)

    def configure(self, active):
        self.stop()
        self.active = active
        if not active or not self.options["overlay_auto_map"]:
            return
        if not auto_map_active(self.options):
            self.status.emit("当前快捷键使用手动图层。请应用 Tab、M 等单键以启用自动识别。")
            return
        if not self.shortcut_ready():
            self.status.emit("自动识别不可用 · 悬浮快捷键未注册，请重新应用单键")
            return
        if not self.foreground.start():
            self.status.emit("前台监测不可用，请关闭同键模式后手动显示")
            return
        self.enabled = True
        if self.receiver:
            self.receiver.on_escape = self.escape
        if not self.caches:
            for key in MAP_DEFINITIONS:
                cache = self.page.map_caches.for_map(key)
                cache.changed.connect(self.reload)
                self.caches[key] = cache
        self.reload()

    def option_changed(self, key):
        if key in ("overlay_auto_map", "overlay_hotkey", "overlay_key_mode"):
            self.configure(self.active)
        elif key == "cache_dir":
            self.cancel()
        elif key == "map_id" and not self.page.auto_switching:
            self.cancel()

    def stop(self):
        self.active = self.enabled = False
        self._close("STOP")
        if self.receiver:
            self.receiver.on_escape = None
            self.receiver.reset_events()
        self.foreground.stop()
        self.prepare.stop()
        self.wheel_unavailable = False
        self.memory_only.clear()
        self.templates.clear()
        self.sources.clear()
        self.queue.clear()
        self.status.emit("手动模式 · 地图自动识别已关闭")

    def reload(self):
        if self.enabled:
            self._close("CACHE_CHANGED")
            self.memory_only.clear()
            self.templates.clear()
            self.sources.clear()
            self.queue = list(self.caches)
            self.status.emit("正在检查本地地图…")
            self.prepare.start(0)

    def prepare_next(self):
        if not self.queue:
            return
        key = self.queue.pop(0)
        cache = self.caches[key]
        try:
            blocks = cache.prepare_signature()
            if blocks:
                if cache.signature_memory_only:
                    self.memory_only.add(key)
                self.templates[key] = blocks
                self.sources[key] = cache.signature_source
        except Exception:
            logging.exception("Could not prepare map signature: %s", key)
        if self.queue:
            self.prepare.start(0)
        else:
            self.report()

    def report(self, reason=""):
        if not self.shortcut_ready():
            self.status.emit("自动识别不可用 · 悬浮快捷键未注册，请重新应用单键")
            return
        missing = "、".join(m.name for k, m in MAP_DEFINITIONS.items() if k not in self.templates)
        details = f" · 未就绪 {missing}" if missing else ""
        if self.memory_only:
            details += f" · {len(self.memory_only)} 张指纹仅本次可用"
        if self.wheel_unavailable:
            details += " · 滚轮暂停不可用，缩放后请自行关图"
        self.status.emit(f"可识别地图 {len(self.templates)}/{len(self.caches)}{details} {reason}".strip())

    def focus_changed(self, hwnd):
        if self.state != MapState.CLOSED and hwnd != self.hwnd:
            self._close("FOCUS_LOST")

    def detach_diagnostics(self):
        if self.diagnostics is not None:
            self.diagnostics.receiver.measure_edges = False
            self.diagnostics = None
            if self.trace and self.trace.outcome == "等待":
                self.trace.outcome = "记录结束"
            self.trace = None
            if self.page.overlay is not None:
                self.page.overlay.trace = None

    def _transition(self, state, event):
        if self.state == state:
            return
        if self.trace is not None:
            self.trace.transition(event, self.state, state)
        self.state = state
        if state != MapState.DETECTING and self.timer is not None:
            self.timer.stop()
            self.timer.deleteLater()
            self.timer = None
        if state not in (MapState.DETECTING, MapState.VISIBLE) and self.receiver:
            self.receiver.stop_wheel()

    def cancel(self):
        self._close("RESET")

    def _hide(self, state, event):
        # Invalidate even a callback already queued before hide. Suspension keeps
        # the same diagnostic request until a real close event arrives.
        self.request_id += 1
        if self.trace is not None and self.state == MapState.VISIBLE and event in (
                "WHEEL", "ESC_CLOSE", "MAP_CLOSE", "HOLD_RELEASE"):
            self.trace.close_key = self.diagnostics.receiver.edge_time
        self._transition(state, event)
        if self.page.overlay is not None:
            self.page.overlay.hide()
        if self.trace is not None:
            if self.trace.outcome == "等待":
                self.trace.outcome = "暂停" if state == MapState.SUSPENDED else "取消"
            elif self.trace.outcome == "已提交":
                self.trace.outcome = "首绘前隐藏"

    def _close(self, event):
        if self.state != MapState.CLOSED:
            self._hide(MapState.CLOSED, event)
            self.trace = None

    def escape(self):
        self._close("ESC_CLOSE")

    def wheel(self, token):
        if token != self.request_id or self.state not in (MapState.DETECTING, MapState.VISIBLE):
            return
        if self.foreground.window() != self.hwnd:
            return self._close("FOCUS_LOST")
        self._hide(MapState.SUSPENDED, "WHEEL")

    def release(self):
        if self.options["overlay_key_mode"] == "hold":
            self._close("HOLD_RELEASE")

    def press(self):
        if not self.enabled or not self.shortcut_ready():
            return
        if self.state != MapState.CLOSED:
            if self.options["overlay_key_mode"] == "toggle":
                self._close("MAP_CLOSE")
            return
        # Keep scheduling on the original clock. Windows Python 3.12's monotonic()
        # may have 15.6 ms resolution, so all diagnostics use perf_counter().
        dispatch = perf_counter() if self.diagnostics is not None else None
        self.started = self.clock()
        self.hwnd = self.foreground.window()
        self.display = self.screen()
        if not self.hwnd or not self.display:
            return
        if self.page.overlay is not None:
            self.page.overlay.hide()
        if self.diagnostics is not None:
            self.trace = self.diagnostics.begin(dispatch, self.page.map_id,
                                                self.options["overlay_key_mode"],
                                                len(self.templates), self.display)
        if self.trace is not None:
            self.trace.memory_maps = ",".join(sorted(self.memory_only))
            self.trace.shortcut = "已注册" if self.receiver else "未绑定"
        if self.trace is not None and self.page.overlay is not None:
            self.trace.previous_layer = self.page.overlay.layer_map_id or ""
        self._transition(MapState.DETECTING, "MAP_OPEN")
        self.candidate = None
        self.frame_seen = False
        self.negative_frames = 0
        self.request_id += 1
        token = self.request_id
        if self.queue or not self.templates:
            self.fail(token, "地图尚未就绪")
            return
        if self.receiver:
            try:
                listening = self.receiver.watch_wheel(lambda: self.wheel(token))
                wheel_error = self.receiver.wheel_error
            except OSError as error:
                listening = False
                wheel_error = getattr(error, "winerror", None)
            if self.trace is not None:
                self.trace.wheel_error = wheel_error
                self.trace.wheel_status = "正常" if listening else "降级"
            degraded = not listening
            if self.wheel_unavailable != degraded:
                self.wheel_unavailable = degraded
                if not listening:
                    logging.warning("Wheel unavailable (%s), continuing without zoom suspension", wheel_error)
                self.report()
        self.index = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(lambda: self.tick(token))
        self.schedule()

    def schedule(self):
        delay = self.slots_ms[self.index] - self.elapsed()
        self.timer.start(max(0, round(delay)))

    def elapsed(self):
        return (self.clock() - self.started) * 1000

    def fail(self, token, reason):
        if token == self.request_id:
            self._transition(MapState.UNRECOGNIZED, "MATCH_FAILED")
            if self.trace is not None:
                self.trace.outcome = "未显示"
                self.trace.reason = reason
            self.report(reason)

    def valid(self, token):
        return (token == self.request_id and self.state == MapState.DETECTING and self.enabled
                and self.elapsed() < 250 and self.foreground.window() == self.hwnd
                and self.screen() == self.display)

    def measured_match(self, trace, evidence):
        from .map_diagnostics import Sample

        sample = Sample(self.slots_ms[self.index])
        try:
            key, confirm = self.matcher(self.display, self.templates, self.index > 0,
                                        sample_record=sample, interface=evidence)
        except (RuntimeError, OSError, ValueError):
            evidence.weak_identity = False
            sample.reason = "抓取异常" if sample.grabbed is None else "处理异常"
            key, confirm = None, False
        if sample.start is not None:
            if sample.end is None:
                sample.end = perf_counter()
            sample.result = ("待复核" if confirm else "命中") if key else "拒绝"
            sample.interface = evidence.verdict
            sample.left, sample.bottom = evidence.left, evidence.bottom
            if key and evidence.verdict == "非地图":
                sample.result, sample.reason = "拒绝", "界面与身份冲突"
            trace.samples.append(sample)
        return key, confirm

    def tick(self, token):
        if token != self.request_id or self.state != MapState.DETECTING:
            return
        if self.elapsed() >= 250:
            return self.fail(token, "识别超时")
        if not self.valid(token):
            return self._close("CONTEXT_LOST")
        while self.index + 1 < len(self.slots_ms) and self.elapsed() >= self.slots_ms[self.index+1]:
            self.index += 1
        evidence = InterfaceEvidence()
        if self.trace is None:
            try:
                key, confirm = self.matcher(self.display, self.templates, self.index > 0, interface=evidence)
            except (RuntimeError, OSError, ValueError):
                evidence.weak_identity = False
                key, confirm = None, False
        else:
            key, confirm = self.measured_match(self.trace, evidence)
        if token != self.request_id:
            return
        # Never infer a closed map from a poor identity score alone. Only the
        # last two slots can reset, and any positive evidence vetoes the reset.
        self.frame_seen |= evidence.verdict == "地图" or bool(key)
        negative = self.index > 0 and evidence.verdict == "非地图" and evidence.weak_identity
        self.negative_frames = self.negative_frames + 1 if negative else 0
        if self.trace is not None:
            self.trace.interface = evidence.verdict
            self.trace.negative_frames = self.negative_frames
        if evidence.verdict == "非地图":
            key = None
        if key and self.candidate and key != self.candidate:
            return self.fail(token, "两次识别结果不一致")
        if key and (not confirm or self.candidate == key):
            cache = self.caches[key]
            if not cache.loaded or cache.source_stamp() != self.sources[key]:
                return self.fail(token, "缓存已变更，请重新加载")
            trace = self.trace
            if trace is not None:
                trace.prediction = key
                trace.commit = perf_counter()
            shown = self.page.show_recognized_map(key, self.display, lambda: self.valid(token))
            if token != self.request_id:
                return
            if trace is not None:
                trace.committed = perf_counter()
                if shown and trace.painted is None:
                    trace.outcome = "已提交"
            if shown:
                self._transition(MapState.VISIBLE, "MATCH_SUCCESS")
                self.report()
            else:
                self.fail(token, "未能显示地图")
            return
        if key:
            self.candidate = key
        self.index += 1
        if self.index == len(self.slots_ms):
            if not self.frame_seen and self.negative_frames >= 2 and self.valid(token):
                if self.trace is not None:
                    self.trace.outcome = "自动复位"
                    self.trace.reason = "连续非地图且身份低分"
                    self.trace.auto_reset = True
                self._close("NON_MAP_RESET")
                self.report("未检测到地图界面，已复位")
                return
            return self.fail(token, "未能确认地图")
        self.schedule()
