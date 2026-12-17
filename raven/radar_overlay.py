"""塔科夫悬浮窗小地图（雷达悬浮层）。"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizeGrip,
    QWidget,
)

from .basemap import resolve_basemap
from .calibration import MapCalibration
from .radar_model import RadarModel, RadarState
from .radar_paint import (
    DEFAULT_LOCAL_ZOOM,
    LABEL_MIN_ZOOM,
    ViewTransform,
    clamp_center,
    clamp_zoom,
    compute_absolute_view,
    fit_scale,
    paint_markers,
    paint_player,
    view_scale,
)
from .tarkov_map_view import MapMarker, interchange_map_dir
from .theme import PALETTES, Palette

OVERLAY_TITLE = "RAVEN 塔科夫小地图"
DEFAULT_SIZE = 360
CORNER_RADIUS = 12
EDGE_MARGIN = 24
MIN_SIZE = 120
MAX_SCREEN_RATIO = 0.8
PIXMAP_DEBOUNCE_MS = 80
PIXMAP_MAX_SIDE = 2048

LOCKED_FLAGS = (
    Qt.Tool
    | Qt.FramelessWindowHint
    | Qt.WindowStaysOnTopHint
    | Qt.WindowTransparentForInput
    | Qt.WindowDoesNotAcceptFocus
)
EDIT_FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint

BADGE_TEXTS = {
    RadarState.LISTENING_UNAVAILABLE: "截图目录不可用，正在重试",
    RadarState.WAITING: "等待位置：进入对局后按游戏截图键",
    RadarState.NO_POSITION: "当前不在对局内",
    RadarState.OUT_OF_BOUNDS: "位置不在此地图范围，请检查所选地图或标定",
}
MISSING_BASEMAP_TEXT = "底图未缓存：请联网下载或检查缓存目录"
# 尚无标定数据时仍显示所选地图的默认底图与标记，仅不绘制玩家位置。
FALLBACK_BASEMAPS = {"interchange-outdoor": "interchange-outdoor-preview.svg"}


def _screen_available(screen) -> QRect:
    return screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)


def _clamp_rect_to_screen(rect: QRect, available: QRect) -> QRect:
    max_w = max(MIN_SIZE, int(available.width() * MAX_SCREEN_RATIO))
    max_h = max(MIN_SIZE, int(available.height() * MAX_SCREEN_RATIO))
    w = max(MIN_SIZE, min(max_w, rect.width()))
    h = max(MIN_SIZE, min(max_h, rect.height()))
    return QRect(rect.x(), rect.y(), w, h)


def default_radar_geometry(screen=None, size: int = DEFAULT_SIZE) -> QRect:
    """默认位置：屏幕可用区域右上角，距边缘 24 px，360×360，受限 120..80% 屏幕。"""

    available = _screen_available(screen or QApplication.primaryScreen())
    side = max(MIN_SIZE, min(size, int(available.width() * MAX_SCREEN_RATIO), int(available.height() * MAX_SCREEN_RATIO)))
    x = available.x() + available.width() - EDGE_MARGIN - side
    y = available.y() + EDGE_MARGIN
    return QRect(x, y, side, side)


def resolve_remembered_geometry(geometry, screens=None) -> QRect:
    """恢复记忆几何；完全不在任何屏幕可用区域内则回退默认位置。"""

    screens = list(screens if screens is not None else QApplication.screens())
    primary = screens[0] if screens else None
    if not geometry or len(geometry) != 4:
        return default_radar_geometry(primary)
    try:
        rect = QRect(int(geometry[0]), int(geometry[1]), int(geometry[2]), int(geometry[3]))
    except (TypeError, ValueError):
        return default_radar_geometry(primary)
    if rect.width() <= 0 or rect.height() <= 0:
        return default_radar_geometry(primary)
    for screen in screens:
        available = _screen_available(screen)
        if rect.intersects(available):
            return _clamp_rect_to_screen(rect, available)
    return default_radar_geometry(primary)


def format_minutes(seconds: float) -> str:
    minutes = max(1.0, float(seconds) / 60.0)
    if abs(minutes - round(minutes)) < 1e-6:
        return str(int(round(minutes)))
    return f"{minutes:.1f}"


class RadarOverlay(QWidget):
    """塔科夫小地图悬浮层：仅负责展示与交互，不读文件、不解析文件名。"""

    visibility_changed = Signal(bool)
    mode_changed = Signal(str)
    close_requested = Signal()

    def __init__(
        self,
        preferences=None,
        cache_root: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.preferences = preferences
        self.cache_root = cache_root
        self._model: RadarModel | None = None
        self._model_connections: list[tuple[object, object]] = []
        self._marker_source: Callable[[], list[MapMarker]] | None = None
        self._palette: Palette = PALETTES["copper"]
        self._editing = False
        self._mode = "local"
        self._follow = True
        self._zoom = DEFAULT_LOCAL_ZOOM
        self._free_center: QPointF | None = None
        self._renderer: QSvgRenderer | None = None
        self._basemap_path: Path | None = None
        self._basemap_pixmap: QPixmap | None = None
        self._basemap_missing = False
        self._logical_size: tuple[float, float] | None = None
        self._drag_offset = None
        self._panning = False
        self._pan_last = QPointF()
        self._state = RadarState.WAITING
        self._fix = None
        self._warning = ""
        self._map_id = ""
        self._calibration: MapCalibration | None = None
        self._restoring = False

        self.setWindowTitle(OVERLAY_TITLE)
        self.setObjectName("radarOverlay")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setMinimumSize(MIN_SIZE, MIN_SIZE)
        self.setWindowFlags(LOCKED_FLAGS)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        self.controls = QWidget(self)
        self.controls.setObjectName("radarControls")
        self.controls_layout = QHBoxLayout(self.controls)
        self.controls_layout.setContentsMargins(8, 4, 8, 4)
        self.controls_layout.setSpacing(4)
        self.lock_button = self._make_button("锁定悬浮层", "锁定悬浮层：恢复鼠标穿透", self.lock)
        self.close_button = self._make_button(
            "关闭小地图", "关闭小地图并停止监听截图目录", self.close_requested.emit
        )
        self.reset_button = self._make_button("复位", "恢复默认位置、尺寸、局部模式与缩放", self.reset_layout)
        self.follow_button = self._make_button("回到玩家", "恢复跟随玩家位置", self.back_to_player)
        self._control_buttons = (self.lock_button, self.close_button, self.reset_button, self.follow_button)
        self.actions_button = QPushButton("操作", self.controls)
        self.actions_button.setObjectName("radarControlButton")
        self.actions_button.setToolTip("小地图编辑操作")
        actions_menu = QMenu(self.actions_button)
        for button in self._control_buttons:
            self.controls_layout.addWidget(button)
            action = actions_menu.addAction(button.text(), button.click)
            if button is self.follow_button:
                self._follow_action = action
        self.actions_button.setMenu(actions_menu)
        self.controls_layout.addWidget(self.actions_button)
        self.zoom_label = QLabel()
        self.zoom_label.setObjectName("radarZoomLabel")
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.controls_layout.addStretch(1)
        self.controls_layout.addWidget(self.zoom_label)
        self.controls.hide()

        self.grip = QSizeGrip(self)
        self.grip.hide()

        self.retry_button = QPushButton("重试", self)
        self.retry_button.setObjectName("radarRetryButton")
        self.retry_button.clicked.connect(self.retry_basemap)
        self.retry_button.hide()

        self._pixmap_timer = QTimer(self)
        self._pixmap_timer.setSingleShot(True)
        self._pixmap_timer.setInterval(PIXMAP_DEBOUNCE_MS)
        self._pixmap_timer.timeout.connect(self._rebuild_pixmap)

        self._load_preferences()
        self._sync_zoom_label()
        self._apply_geometry(resolve_remembered_geometry(self._saved_geometry))
        self._layout_children()

    # ------------------------------------------------------------------ 构造辅助
    def _make_button(self, text: str, tooltip: str, slot) -> QPushButton:
        button = QPushButton(text, self.controls)
        button.setObjectName("radarControlButton")
        button.setToolTip(tooltip)
        button.setFocusPolicy(Qt.NoFocus)
        button.clicked.connect(slot)
        return button

    @property
    def _saved_geometry(self):
        if self.preferences is None:
            return None
        try:
            return self.preferences.tarkov_overlay().get("geometry")
        except Exception:
            return None

    def _load_preferences(self) -> None:
        if self.preferences is None:
            return
        try:
            overlay = self.preferences.tarkov_overlay()
        except Exception:
            overlay = {}
        self._restoring = True
        self._zoom = clamp_zoom(overlay.get("zoom", DEFAULT_LOCAL_ZOOM))
        self._mode = "overview" if overlay.get("mode") == "overview" else "local"
        self._follow = bool(overlay.get("follow", True))
        self._restoring = False

    def _sync_zoom_label(self) -> None:
        local = self._mode == "local"
        self.follow_button.setEnabled(local)
        self._follow_action.setEnabled(local)
        self.zoom_label.setText(f"{round(self._zoom * 100)}%" if local else "全图")
        self._layout_controls()

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        if mode not in ("local", "overview") or mode == self._mode:
            return
        self._mode = mode
        self._panning = False
        if mode == "local":
            self._follow = True
            self._free_center = None
            self._persist(mode=mode, follow=True)
        else:
            self._persist(mode=mode)
        self._sync_zoom_label()
        self._basemap_pixmap = None
        self.update()
        self.mode_changed.emit(mode)

    def _persist(self, **changes) -> None:
        if self.preferences is None:
            return
        try:
            self.preferences.set_tarkov_overlay(**changes)
        except Exception:
            pass

    # ------------------------------------------------------------------ 外部接口
    def set_model(self, model: RadarModel | None) -> None:
        if self._model is not None:
            for signal, slot in self._model_connections:
                try:
                    signal.disconnect(slot)
                except Exception:
                    pass
        self._model = model
        self._model_connections = []
        if model is not None:
            self._connect(model.state_changed, self._on_model_changed)
            self._connect(model.fix_changed, self._on_model_changed)
            self._connect(model.warning_changed, self._on_model_changed)
            self._connect(model.markers_changed, self._on_model_changed)
        self._on_model_changed()

    def _connect(self, signal, slot) -> None:
        signal.connect(slot)
        self._model_connections.append((signal, slot))

    def set_marker_source(self, source: Callable[[], list[MapMarker]] | None) -> None:
        self._marker_source = source
        self.update()

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    @property
    def editing(self) -> bool:
        return self._editing

    @property
    def follow(self) -> bool:
        return self._follow

    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def basemap_missing(self) -> bool:
        return self._basemap_missing

    def badge_text(self) -> str:
        if self._state == RadarState.LOCATED:
            taken = getattr(self._fix, "taken_at", None) if self._fix is not None else None
            if taken is not None:
                return f"位置时间 {taken.strftime('%H:%M')}"
            return "已定位"
        if self._state == RadarState.STALE:
            timeout = self._model.position_timeout_s if self._model is not None else 300
            return f"位置已过期（超过 {format_minutes(timeout)} 分钟）"
        return BADGE_TEXTS.get(self._state, BADGE_TEXTS[RadarState.WAITING])

    def edit(self) -> None:
        """进入编辑状态：取消鼠标穿透与不抢焦点，显示控制栏与尺寸手柄。"""

        if not self._editing:
            geometry = self.geometry()
            self._editing = True
            # Qt 会根据鼠标穿透属性更新原生窗口样式，须先清除属性。
            self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            self.setAttribute(Qt.WA_ShowWithoutActivating, False)
            self.setWindowFlags(EDIT_FLAGS)
            self.controls.show()
            self.grip.show()
            self._sync_retry_button()
            self.setGeometry(geometry)
            self._persist(locked=False)
            self.update()
        self.show()
        self.raise_()
        self.activateWindow()

    def lock(self) -> None:
        """退出编辑状态：保存几何并恢复鼠标穿透。"""

        if not self._editing:
            self._apply_locked_flags()
            return
        self._editing = False
        self.controls.hide()
        self.grip.hide()
        self.retry_button.hide()
        self._apply_locked_flags()
        self._persist(geometry=self._geometry_list(), locked=True)
        self.update()

    def _apply_locked_flags(self) -> None:
        visible = self.isVisible()
        geometry = self.geometry()
        self.setWindowFlags(LOCKED_FLAGS)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(geometry)
        if visible:
            self.show()
        self.update()

    def _geometry_list(self) -> list[int]:
        geometry = self.geometry()
        return [geometry.x(), geometry.y(), geometry.width(), geometry.height()]

    def reset_layout(self) -> None:
        """复位：默认位置、尺寸、跟随模式与默认缩放。"""

        screen = self.screen() or QApplication.primaryScreen()
        self._apply_geometry(default_radar_geometry(screen))
        self._follow = True
        self._free_center = None
        self._zoom = DEFAULT_LOCAL_ZOOM
        self.set_mode("local")
        self._sync_zoom_label()
        self._persist(geometry=self._geometry_list(), follow=True, zoom=self._zoom)
        self._schedule_pixmap()
        self.update()

    def back_to_player(self) -> None:
        if self._mode != "local":
            return
        self._follow = True
        self._free_center = None
        self._persist(follow=True)
        self.update()

    def toggle_visibility(self) -> bool:
        if self.isVisible():
            self.hide()
            self.visibility_changed.emit(False)
            return False
        self.show()
        self.raise_()
        self.visibility_changed.emit(True)
        return True

    def hide_radar(self) -> None:
        if self.isVisible():
            self.hide()
            self.visibility_changed.emit(False)

    def retry_basemap(self) -> None:
        self._load_basemap(force=True)
        self.update()

    # ------------------------------------------------------------------ 模型同步
    def _on_model_changed(self, *_args) -> None:
        model = self._model
        if model is None:
            self._state = RadarState.WAITING
            self._fix = None
            self._warning = ""
            self._calibration = None
            self._map_id = ""
            self._renderer = None
            self._basemap_path = None
            self._basemap_pixmap = None
            self._logical_size = None
            self._basemap_missing = False
            self._sync_retry_button()
            self.update()
            return
        self._state = model.state
        had_fix = self._fix is not None
        self._fix = model.fix
        if self._mode == "local" and had_fix != (self._fix is not None):
            self._basemap_pixmap = None
        self._warning = model.warning
        previous_map = self._map_id
        self._map_id = model.map_id
        calibration = model.calibration
        if calibration is not self._calibration or self._map_id != previous_map:
            self._calibration = calibration
            self._load_basemap()
        size = self._view_size()
        if self._mode == "local" and not self._follow and self._free_center is None and size is not None:
            self._free_center = QPointF(size[0] / 2.0, size[1] / 2.0)
        self.update()

    def _view_size(self) -> tuple[float, float] | None:
        if self._calibration is not None:
            return self._calibration.logical_size
        return self._logical_size

    def _fallback_basemap_path(self) -> Path | None:
        filename = FALLBACK_BASEMAPS.get(self._map_id)
        if not filename:
            return None
        try:
            path = interchange_map_dir() / filename
        except OSError:
            return None
        return path if path.is_file() else None

    def _load_basemap(self, force: bool = False) -> None:
        calibration = self._calibration
        if calibration is None:
            path = self._fallback_basemap_path()
        else:
            path = resolve_basemap(calibration, self.cache_root)
            if (
                not force
                and self._renderer is not None
                and self._basemap_path is not None
                and self._basemap_path == path
                and self._basemap_path.is_file()
            ):
                self._basemap_missing = False
                self._logical_size = calibration.logical_size
                return
        if path is None:
            self._renderer = None
            self._basemap_path = None
            self._basemap_pixmap = None
            self._basemap_missing = calibration is not None or bool(self._map_id in FALLBACK_BASEMAPS)
            self._logical_size = None
            self._sync_retry_button()
            return
        renderer = QSvgRenderer(str(path))
        if not renderer.isValid():
            self._renderer = None
            self._basemap_path = None
            self._basemap_pixmap = None
            self._basemap_missing = True
            self._logical_size = None
        else:
            self._renderer = renderer
            self._basemap_path = path
            self._basemap_pixmap = None
            self._basemap_missing = False
            if calibration is not None:
                self._logical_size = calibration.logical_size
            else:
                box = renderer.viewBoxF()
                if box.width() > 0 and box.height() > 0:
                    self._logical_size = (box.width(), box.height())
                else:
                    self._logical_size = (885.0, 851.0)
            self._rebuild_pixmap()
        self._sync_retry_button()

    def _sync_retry_button(self) -> None:
        show = self._editing and self._basemap_missing
        self.retry_button.setVisible(show)
        if show:
            self._layout_children()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._layout_children()
        self._schedule_pixmap()

    # ------------------------------------------------------------------ 几何与布局
    def _apply_geometry(self, rect: QRect) -> None:
        self.setGeometry(rect)

    def _layout_controls(self) -> None:
        margins = self.controls_layout.contentsMargins()
        full_width = (
            margins.left() + margins.right()
            + sum(button.sizeHint().width() for button in self._control_buttons)
            + self.zoom_label.sizeHint().width()
            + len(self._control_buttons) * self.controls_layout.spacing()
        )
        compact = self.width() < full_width
        for button in self._control_buttons:
            button.setVisible(not compact)
        self.actions_button.setVisible(compact)
        self.controls.setGeometry(0, 0, self.width(), 34)

    def _layout_children(self) -> None:
        width = max(1, self.width())
        self._layout_controls()
        self.retry_button.adjustSize()
        bw = self.retry_button.width()
        self.retry_button.move(max(8, (width - bw) // 2), self.height() // 2 + 18)
        grip_size = self.grip.sizeHint()
        inset = 4 if CORNER_RADIUS > 0 else 0
        self.grip.move(self.width() - grip_size.width() - inset, self.height() - grip_size.height() - inset)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_children()
        self._schedule_pixmap()

    def _schedule_pixmap(self) -> None:
        if self._renderer is not None:
            self._pixmap_timer.start()

    def _current_view(self) -> ViewTransform | None:
        size = self._view_size()
        if size is None:
            return None
        width = float(max(1, self.width()))
        height = float(max(1, self.height()))
        mw, mh = float(size[0]), float(size[1])
        if mw <= 0 or mh <= 0:
            return None
        fix = self._fix
        if self._mode == "overview" or fix is None:
            return compute_absolute_view(
                width, height, mw, mh, fit_scale(width, height, mw, mh), QPointF(mw / 2, mh / 2)
            )
        if self._follow:
            scale = view_scale(mw, mh, self._zoom)
            return compute_absolute_view(
                width, height, mw, mh, scale, QPointF(fix.px, fix.py), clamp=False
            )
        scale = view_scale(mw, mh, self._zoom)
        center = self._free_center if self._free_center is not None else QPointF(mw / 2.0, mh / 2.0)
        return compute_absolute_view(width, height, mw, mh, scale, center, clamp=True)

    def _rebuild_pixmap(self) -> None:
        renderer = self._renderer
        size = self._view_size()
        if renderer is None or size is None:
            self._basemap_pixmap = None
            return
        view = self._current_view()
        if view is None or view.scale <= 0:
            self._basemap_pixmap = None
            return
        dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
        mw, mh = float(size[0]), float(size[1])
        px_w = mw * view.scale * dpr
        px_h = mh * view.scale * dpr
        if px_w <= 0 or px_h <= 0:
            self._basemap_pixmap = None
            return
        longest = max(px_w, px_h)
        if longest > PIXMAP_MAX_SIDE:
            ratio = PIXMAP_MAX_SIDE / longest
            px_w *= ratio
            px_h *= ratio
        pixmap = QPixmap(max(1, int(round(px_w))), max(1, int(round(px_h))))
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        renderer.render(painter, QRectF(0, 0, pixmap.width(), pixmap.height()))
        painter.end()
        pixmap.setDevicePixelRatio(1.0)
        self._basemap_pixmap = pixmap
        self.update()

    # ------------------------------------------------------------------ 交互
    def wheelEvent(self, event) -> None:
        if not self._editing or self._mode != "local" or self._fix is None:
            event.ignore()
            return
        delta = event.angleDelta().y()
        if delta == 0:
            event.ignore()
            return
        factor = 1.15 ** (delta / 120.0)
        self._apply_zoom(factor, event.position())
        event.accept()

    def _apply_zoom(self, factor: float, anchor: QPointF | None) -> None:
        if self._mode != "local" or self._fix is None or factor <= 0 or not math.isfinite(factor):
            return
        size = self._view_size()
        new_zoom = clamp_zoom(self._zoom * factor)
        if size is None:
            self._zoom = new_zoom
            self._sync_zoom_label()
            self._persist(zoom=self._zoom)
            self._schedule_pixmap()
            self.update()
            return
        view = self._current_view()
        if view is None:
            return
        width = float(max(1, self.width()))
        height = float(max(1, self.height()))
        mw, mh = float(size[0]), float(size[1])
        if anchor is None:
            anchor = QPointF(width / 2.0, height / 2.0)
        old_anchor_map = view.to_map(anchor.x(), anchor.y())
        self._zoom = new_zoom
        if not self._follow:
            new_scale = view_scale(mw, mh, new_zoom)
            if new_scale > 0:
                center = QPointF(
                    old_anchor_map.x() - (anchor.x() - width / 2.0) / new_scale,
                    old_anchor_map.y() - (anchor.y() - height / 2.0) / new_scale,
                )
                self._free_center = clamp_center(center, mw, mh)
        # follow 模式：中心仍是玩家（或地图中心），缩放只改变比例尺。
        self._sync_zoom_label()
        self._persist(zoom=self._zoom)
        self._schedule_pixmap()
        self.update()

    def mousePressEvent(self, event) -> None:
        if not self._editing:
            event.ignore()
            return
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()
            event.accept()
            return
        if event.button() == Qt.RightButton and self._mode == "local" and self._fix is not None:
            view = self._current_view()
            if view is None:
                event.ignore()
                return
            self._panning = True
            self._pan_last = event.position()
            self._follow = False
            if self._free_center is None:
                self._free_center = QPointF(view.center)
            self._persist(follow=False)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not self._editing:
            event.ignore()
            return
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        if self._panning and event.buttons() & Qt.RightButton:
            view = self._current_view()
            size = self._view_size()
            if view is None or size is None or view.scale <= 0:
                return
            pos = event.position()
            delta = pos - self._pan_last
            self._pan_last = pos
            center = self._free_center if self._free_center is not None else QPointF(view.center)
            center = QPointF(center.x() - delta.x() / view.scale, center.y() - delta.y() / view.scale)
            self._free_center = clamp_center(center, float(size[0]), float(size[1]))
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            if self._drag_offset is not None:
                self._drag_offset = None
                self._persist(geometry=self._geometry_list())
        if event.button() == Qt.RightButton:
            self._panning = False
        super().mouseReleaseEvent(event)

    def hideEvent(self, event) -> None:
        if self._editing:
            self._persist(geometry=self._geometry_list())
        super().hideEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self._editing and event.button() == Qt.LeftButton:
            self.back_to_player()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        width = self.width()
        height = self.height()
        if CORNER_RADIUS > 0:
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(0.5, 0.5, width - 1.0, height - 1.0), CORNER_RADIUS, CORNER_RADIUS)
            painter.setClipPath(clip)
        painter.fillRect(self.rect(), QColor("#0e1215"))

        view = self._current_view()
        if view is not None and not self._basemap_missing:
            self._paint_basemap(painter, view)
            markers = self._marker_source() if self._marker_source is not None else []
            show_markers = True
            if self.preferences is not None:
                try:
                    show_markers = bool(self.preferences.tarkov_overlay().get("show_markers", True))
                except Exception:
                    show_markers = True
            if show_markers and markers:
                paint_markers(
                    painter,
                    view,
                    markers,
                    show_labels=(
                        self._mode == "local" and self._fix is not None and self._zoom >= LABEL_MIN_ZOOM
                    ),
                    widget_width=width,
                    widget_height=height,
                    palette=self._palette,
                )
            if self._fix is not None and self._state in (RadarState.LOCATED, RadarState.STALE):
                screen = view.to_screen(self._fix.px, self._fix.py)
                paint_player(
                    painter,
                    screen,
                    self._fix.yaw,
                    stale=self._state == RadarState.STALE,
                    show_fov=True,
                )


        if self._basemap_missing:
            self._paint_missing_basemap(painter, width, height)

        self._paint_badge(painter)
        if not self._editing:
            mode_rect = QRectF(width - 50, height - 29, 40, 19)
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(12)
            painter.setFont(font)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(8, 12, 16, 230))
            painter.drawRoundedRect(mode_rect, 5, 5)
            painter.setPen(QColor("#f3d1a8"))
            painter.drawText(mode_rect, Qt.AlignCenter, "全图" if self._mode == "overview" else "局部")

        if self._editing:
            pen = QPen(QColor("#eab991"), 2, Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(1, 1, width - 2, height - 2), CORNER_RADIUS, CORNER_RADIUS)
        elif CORNER_RADIUS > 0:
            pen = QPen(QColor(255, 255, 255, 26), 1)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), CORNER_RADIUS, CORNER_RADIUS)
        painter.end()

    def _paint_basemap(self, painter: QPainter, view: ViewTransform) -> None:
        if self._basemap_pixmap is None:
            self._rebuild_pixmap()
        if self._basemap_pixmap is None or self._basemap_pixmap.isNull():
            return
        size = self._view_size()
        if size is None:
            return
        mw, mh = float(size[0]), float(size[1])
        top_left = view.to_screen(0.0, 0.0)
        bottom_right = view.to_screen(mw, mh)
        target = QRectF(top_left, bottom_right)
        painter.drawPixmap(target, self._basemap_pixmap, QRectF(self._basemap_pixmap.rect()))

    def _paint_missing_basemap(self, painter: QPainter, width: int, height: int) -> None:
        card_w = min(max(180, width - 32), 300)
        card_h = 96 if self._editing else 72
        card = QRectF((width - card_w) / 2.0, (height - card_h) / 2.0, card_w, card_h)
        painter.setPen(QPen(QColor(255, 255, 255, 60), 1, Qt.DashLine))
        painter.setBrush(QColor(16, 18, 20, 220))
        painter.drawRoundedRect(card, 8, 8)
        painter.setPen(QColor("#f2ece2"))
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(12)
        painter.setFont(font)
        text_rect = QRectF(card.left() + 10, card.top() + 10, card.width() - 20, card.height() - 20)
        painter.drawText(text_rect, Qt.AlignCenter | Qt.TextWordWrap, MISSING_BASEMAP_TEXT)

    def _paint_badge(self, painter: QPainter) -> None:
        if self._model is None:
            return
        text = self.badge_text()
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        pad_x = 8
        pad_y = 4
        text_w = metrics.horizontalAdvance(text)
        text_h = metrics.height()
        width = self.width()
        x = 10
        y = 10 + (self.controls.height() if self._editing else 0)
        badge = QRectF(x, y, min(text_w + pad_x * 2, max(40, width - 20)), text_h + pad_y * 2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(8, 12, 16, 210))
        painter.drawRoundedRect(badge, 4, 4)
        painter.setPen(QColor("#e2ad71"))
        painter.drawText(badge.adjusted(pad_x, 0, -pad_x, 0), Qt.AlignVCenter | Qt.AlignLeft, text)

        if self._warning:
            weak_font = QFont("Microsoft YaHei UI")
            weak_font.setPixelSize(10)
            painter.setFont(weak_font)
            weak_metrics = painter.fontMetrics()
            weak_rect = QRectF(x, badge.bottom() + 4, max(40, width - 20), weak_metrics.height() + 4)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(8, 12, 16, 170))
            painter.drawRoundedRect(weak_rect, 4, 4)
            painter.setPen(QColor(242, 236, 226, 150))
            painter.drawText(weak_rect.adjusted(pad_x, 0, -pad_x, 0), Qt.AlignVCenter | Qt.AlignLeft, self._warning)
