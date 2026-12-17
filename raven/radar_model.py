"""悬浮窗小地图状态模型：只消费截图文件元数据，不依赖任何窗口。"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from .calibration import MapCalibration
from .screenshot_name import (
    InvalidName,
    NoPosition,
    ParsedScreenshot,
    parse_screenshot_name,
)
from .watcher import ScreenshotFile


INVALID_LOG_LIMIT_PER_MINUTE = 10
WARNING_TEXT = "发现无法识别的截图文件名（已记录）"


class RadarState(Enum):
    LISTENING_UNAVAILABLE = "listening_unavailable"
    WAITING = "waiting"
    NO_POSITION = "no_position"
    LOCATED = "located"
    OUT_OF_BOUNDS = "out_of_bounds"
    STALE = "stale"


@dataclass(frozen=True)
class PositionFix:
    """一次可信的定位结果，坐标为地图逻辑坐标。"""

    px: float
    py: float
    yaw: float
    taken_at: datetime | None = None
    located_at: float = 0.0
    name: str = ""
    stale: bool = False


class RadarModel(QObject):
    state_changed = Signal(object)
    fix_changed = Signal(object)
    markers_changed = Signal()
    warning_changed = Signal(str)

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        log_path: Path | None = None,
        position_timeout_s: float = 300.0,
        invalid_log_limit: int = INVALID_LOG_LIMIT_PER_MINUTE,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._clock = clock
        self._log_path = Path(log_path) if log_path is not None else None
        self._timeout_s = float(position_timeout_s)
        self._invalid_log_limit = max(1, int(invalid_log_limit))
        self._enabled = False
        self._available = True
        self._map_id = ""
        self._calibration: MapCalibration | None = None
        self._event: str | None = None
        self._located_fix: PositionFix | None = None
        self._last_parsed: ParsedScreenshot | None = None
        self._last_received_at: float = 0.0
        self._warning = ""
        self._invalid_logged: set[str] = set()
        self._invalid_times: list[float] = []
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setSingleShot(True)
        self._expiry_timer.timeout.connect(self.refresh)
        self._state, self._fix = self._compute()

    # ------------------------------------------------------------------ 状态读取

    @property
    def state(self) -> RadarState:
        return self._state

    @property
    def fix(self) -> PositionFix | None:
        return self._fix

    @property
    def warning(self) -> str:
        return self._warning

    @property
    def radar_enabled(self) -> bool:
        return self._enabled

    @property
    def directory_available(self) -> bool:
        return self._available

    @property
    def map_id(self) -> str:
        return self._map_id

    @property
    def calibration(self) -> MapCalibration | None:
        return self._calibration

    @property
    def position_timeout_s(self) -> float:
        return self._timeout_s

    # ------------------------------------------------------------------ 配置入口

    def set_radar_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self._enabled == enabled:
            return
        self._enabled = enabled
        self._reset_position()
        self._update()

    def set_directory_available(self, available: bool) -> None:
        available = bool(available)
        if self._available == available:
            return
        self._available = available
        self._reset_position()
        self._update()

    def set_map(self, map_id: str) -> None:
        map_id = str(map_id)
        changed = map_id != self._map_id
        self._map_id = map_id
        if self._calibration is not None and map_id and self._calibration.map_id != map_id:
            self._calibration = None
        self._reset_position()
        self._update()
        if changed:
            self.markers_changed.emit()

    def set_calibration(self, calibration: MapCalibration | None) -> None:
        self._calibration = calibration
        if self._last_parsed is not None and self._event in ("located", "out_of_bounds"):
            self._apply_parsed(self._last_parsed, self._last_received_at)
        else:
            self._update()

    def set_position_timeout(self, seconds: float) -> None:
        try:
            value = float(seconds)
        except (TypeError, ValueError):
            return
        if value < 0:
            return
        if value == self._timeout_s:
            return
        self._timeout_s = value
        self._update()

    def refresh(self) -> None:
        """按当前时钟重新评估状态（过期检查）。"""

        self._update()

    def reset_position(self) -> None:
        """清除最近一次位置与瞬时提示，回到等待位置（不改变开关与可用性）。"""

        self._reset_position()
        self._update()

    # ------------------------------------------------------------------ 文件处理

    def handle_file(self, file: ScreenshotFile) -> None:
        if not self._enabled or not self._available:
            return
        name = str(file.name)
        received_at = self._clock()
        elapsed_ms = self._elapsed_since_mtime(file, received_at)
        result = parse_screenshot_name(name)
        if isinstance(result, InvalidName):
            self._handle_invalid(name, received_at, elapsed_ms)
            return
        if isinstance(result, NoPosition):
            self._last_parsed = None
            self._event = "no_position"
            self._located_fix = None
            self._set_warning("")
            self._log("no_position", name, elapsed_ms)
            self._update()
            return
        self._last_parsed = result
        self._last_received_at = received_at
        self._apply_parsed(result, received_at, elapsed_ms=elapsed_ms)

    def _apply_parsed(
        self,
        parsed: ParsedScreenshot,
        received_at: float,
        *,
        elapsed_ms: float | None = None,
    ) -> None:
        calibration = self._calibration
        if calibration is None or (
            self._map_id and calibration.map_id != self._map_id
        ):
            self._event = None
            self._located_fix = None
            self._update()
            return
        point = calibration.world_to_map(parsed.x, parsed.z)
        if point is None:
            self._event = "out_of_bounds"
            self._located_fix = None
            self._set_warning("")
            self._log("out_of_bounds", parsed.name, elapsed_ms)
            self._update()
            return
        yaw = (parsed.yaw + calibration.yaw_offset_deg) % 360.0
        self._event = "located"
        self._located_fix = PositionFix(
            px=point.x(),
            py=point.y(),
            yaw=yaw,
            taken_at=parsed.taken_at,
            located_at=received_at,
            name=parsed.name,
            stale=False,
        )
        self._set_warning("")
        self._log("located", parsed.name, elapsed_ms)
        self._update()

    def _handle_invalid(self, name: str, received_at: float, elapsed_ms: float | None) -> None:
        """格式异常不改变定位状态，只记录并给出弱提示（去重 + 每分钟限流）。"""

        self._invalid_times = [
            stamp for stamp in self._invalid_times if received_at - stamp < 60.0
        ]
        logged = False
        if name not in self._invalid_logged and len(self._invalid_times) < self._invalid_log_limit:
            self._invalid_logged.add(name)
            self._invalid_times.append(received_at)
            self._log("invalid_name", name, elapsed_ms)
            logged = True
        if logged:
            self._set_warning(WARNING_TEXT)

    # ------------------------------------------------------------------ 内部状态

    def _reset_position(self) -> None:
        self._event = None
        self._located_fix = None
        self._last_parsed = None
        self._last_received_at = 0.0
        self._set_warning("")

    def _set_warning(self, text: str) -> None:
        if self._warning == text:
            return
        self._warning = text
        self.warning_changed.emit(text)

    def _compute(self) -> tuple[RadarState, PositionFix | None]:
        if not self._enabled or not self._available:
            return RadarState.LISTENING_UNAVAILABLE, None
        if self._event == "no_position":
            return RadarState.NO_POSITION, None
        if self._event == "out_of_bounds":
            return RadarState.OUT_OF_BOUNDS, None
        if self._event == "located" and self._located_fix is not None:
            fix = self._located_fix
            if self._timeout_s > 0 and (self._clock() - fix.located_at) > self._timeout_s:
                return RadarState.STALE, replace(fix, stale=True)
            return RadarState.LOCATED, fix
        return RadarState.WAITING, None

    def _update(self) -> None:
        state, fix = self._compute()
        previous_state, previous_fix = self._state, self._fix
        self._state, self._fix = state, fix
        if state != previous_state:
            self.state_changed.emit(state)
        if fix != previous_fix:
            self.fix_changed.emit(fix)
        self._sync_expiry_timer()

    def _sync_expiry_timer(self) -> None:
        if self._state is RadarState.LOCATED and self._timeout_s > 0 and self._fix is not None:
            remaining = self._fix.located_at + self._timeout_s - self._clock()
            interval = max(10, int(max(0.0, remaining) * 1000.0) + 10)
            self._expiry_timer.start(interval)
        else:
            self._expiry_timer.stop()

    # ------------------------------------------------------------------ 诊断日志

    def _elapsed_since_mtime(self, file: ScreenshotFile, received_at: float) -> float | None:
        try:
            mtime = float(file.mtime)
        except (AttributeError, TypeError, ValueError):
            return None
        if mtime <= 0:
            return None
        return max(0.0, time.time() - mtime) * 1000.0

    def _log(self, event: str, name: str, elapsed_ms: float | None = None) -> None:
        if self._log_path is None:
            return
        safe_name = Path(str(name)).name
        stamp = datetime.now().isoformat(timespec="seconds")
        parts = [stamp, f"event={event}", f"file={safe_name}"]
        if elapsed_ms is not None:
            parts.append(f"elapsed_ms={elapsed_ms:.0f}")
        line = " ".join(parts) + "\n"
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with self._log_path.open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass
