import stat
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryFile

from PySide6.QtCore import QEasingCurve, QEvent, QTimer, QRectF, Qt, QSize, Signal, QSignalBlocker, QVariantAnimation
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QSizePolicy,
    QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QScrollArea, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from . import __version__
from .cache_files import cache_entry_exists, cache_paths, copy_cache_files
from .cache_panel import CachePanel
from .catalog_view import EntryBanner, font
from .hotkey import HUNT_SHORTCUTS, auto_map_active, shortcut_codes, shortcut_conflicts
from .library import MAP_LABEL_LANGUAGES, THEMES
from .status_mark import system_animations_enabled
from .theme import PALETTES, glyph, wordmark
from .translation_editor import TranslationPanel

NAV_ICONS = {"常规": "sliders", "快捷键": "keyboard", "离线资料": "layers", "中文资料": "book"}


class SettingsNavDelegate(QStyledItemDelegate):
    """Keep QListWidget input and accessibility, slide one highlight across rows."""

    ROW_HEIGHT = 42

    def __init__(self, nav, colors):
        super().__init__(nav)
        self.nav = nav
        self.colors = colors
        self.position = None
        self.slide = QVariantAnimation(self)
        self.slide.setDuration(200)
        self.slide.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.slide.valueChanged.connect(self._move)
        nav.currentRowChanged.connect(self.follow)

    def sizeHint(self, option, index):
        return QSize(158, self.ROW_HEIGHT)

    def _move(self, position):
        self.position = position
        self.nav.viewport().update()

    def follow(self, row):
        self.slide.stop()
        if row < 0:
            self._move(None)
        elif self.position is None or not self.nav.isVisible() or not system_animations_enabled():
            self._move(float(row))
        else:
            start = self.position
            self.slide.setStartValue(start)
            self.slide.setEndValue(float(row))
            self.slide.start()

    def paint(self, painter, option, index):
        colors = self.colors
        selected = index.row() == self.nav.currentRow()
        hot = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rect = option.rect
        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        box = QRectF(rect).adjusted(1, 2, -1, -2)
        if hot and not selected:
            painter.setBrush(QColor(colors.hover))
            painter.drawRoundedRect(box, 7, 7)
        if self.position is not None:
            active = box.translated(0, (self.position - index.row()) * rect.height())
            if active.intersects(QRectF(rect)):
                painter.setBrush(QColor(colors.selected))
                painter.drawRoundedRect(active, 7, 7)
                painter.setBrush(QColor(colors.accent))
                painter.drawRoundedRect(QRectF(active.left() + 4, active.center().y() - 9, 3, 18), 1.5, 1.5)
        if selected and option.state & QStyle.StateFlag.State_KeyboardFocusChange and self.nav.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors.accent), 1))
            painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 7, 7)
        text = index.data()
        icon_color = colors.accent if selected or hot else colors.muted
        glyph(NAV_ICONS[text], icon_color).paint(painter, rect.x() + 16, rect.y() + 13, 16, 16)
        painter.setFont(font(14, selected))
        painter.setPen(QColor(colors.accent if selected else colors.text if hot else colors.muted))
        painter.drawText(rect.adjusted(42, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, text)
        painter.restore()


class ShortcutEdit(QKeySequenceEdit):
    """QKeySequenceEdit 把 Tab 当成切换焦点的键，这里改成录成快捷键。"""

    MOUSE_BUTTON_LABELS = {
        Qt.MouseButton.XButton1: "Mouse X1",
        Qt.MouseButton.XButton2: "Mouse X2",
    }
    shortcut_captured = Signal()

    def __init__(self, *args, **kwargs):
        self._mouse_label = ""
        self._display_line = None
        super().__init__(*args, **kwargs)
        self._display_line = self.findChild(QLineEdit)
        self._capture_timer = QTimer(self)
        self._capture_timer.setSingleShot(True)
        self._capture_timer.setInterval(50)
        self._capture_timer.timeout.connect(self.shortcut_captured.emit)
        if self._display_line is not None:
            self._display_line.installEventFilter(self)

    def setKeySequence(self, sequence):
        self._mouse_label = ""
        super().setKeySequence(sequence)

    def shortcut_label(self) -> str:
        return self._mouse_label or self.keySequence().toString(QKeySequence.SequenceFormat.PortableText)

    def set_shortcut_label(self, label: str) -> None:
        if label in self.MOUSE_BUTTON_LABELS.values():
            self._mouse_label = label
            super().clear()
            if self._display_line is not None:
                self._display_line.setText(label)
        else:
            self._mouse_label = ""
            self.setKeySequence(QKeySequence(label))

    def keyPressEvent(self, event):
        self._mouse_label = ""
        super().keyPressEvent(event)
        self._capture_timer.start()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if self._mouse_label:
            self._restore_mouse_display()

    def mousePressEvent(self, event):
        label = self.MOUSE_BUTTON_LABELS.get(event.button())
        if label is not None:
            self._capture_mouse_label(label)
            event.accept()
            return
        super().mousePressEvent(event)

    def eventFilter(self, watched, event):
        if watched is self._display_line and event.type() == QEvent.Type.MouseButtonPress:
            label = self.MOUSE_BUTTON_LABELS.get(event.button())
            if label is not None:
                self._capture_mouse_label(label)
                return True
        if watched is self._display_line and event.type() == QEvent.Type.FocusOut and self._mouse_label:
            self._restore_mouse_display()
            return True
        return super().eventFilter(watched, event)

    def _capture_mouse_label(self, label: str) -> None:
        self._mouse_label = label
        super().clear()
        self._restore_mouse_display()
        self._capture_timer.start()

    def _restore_mouse_display(self) -> None:
        if self._display_line is not None:
            self._display_line.setText(self._mouse_label)

    def event(self, event):
        if (event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Tab
                and not event.modifiers()):
            self.setKeySequence(QKeySequence(Qt.Key.Key_Tab))
            event.accept()
            return True
        return super().event(event)


class SettingsPage(QWidget):
    shortcut_requested = Signal(str)
    overlay_shortcut_requested = Signal(str)
    overlay_edit_shortcut_requested = Signal(str)
    map_shortcut_requested = Signal(str, str)
    check_updates_requested = Signal()

    def __init__(self, preferences, cache, cards, images=None, maps=None, *, hunt_only=False):
        super().__init__()
        self.preferences = preferences
        self.cache = cache
        self.images = images
        self.maps = maps
        self.boxes = {}
        self.page_watermark = None
        self.palette = PALETTES[preferences.options["theme"]]
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(18)
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setAccessibleName("设置分类")
        self.nav.setFixedWidth(158)
        self.nav.setMouseTracking(True)
        self.nav_style = SettingsNavDelegate(self.nav, self.palette)
        self.nav.setItemDelegate(self.nav_style)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.nav, 0, Qt.AlignmentFlag.AlignTop)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)

        general = self.page("常规", "界面主题、速查窗行为，以及地图据点的标注方式。", watermark=True)
        self.section(general, "界面主题")
        appearance = QHBoxLayout()
        appearance.setSpacing(10)
        group = QButtonGroup(self)
        self.themes = {}
        self.theme_labels = {}
        for key, label in THEMES.items():
            button = QPushButton()
            button.setObjectName("themeChoice")
            button.setAccessibleName(label)
            button.setFixedHeight(100)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setCheckable(True)
            group.addButton(button)
            button.setChecked(key == preferences.options["theme"])
            button.clicked.connect(lambda checked, name=key: self.save_theme(name))
            preview = EntryBanner(preview_theme=key)
            preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            preview.setFixedHeight(60)
            column = QVBoxLayout(button)
            column.setContentsMargins(6, 6, 6, 7)
            column.setSpacing(6)
            column.addWidget(preview)
            caption = QLabel(label)
            caption.setObjectName("themeLabel")
            caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            caption.setProperty("active", key == preferences.options["theme"])
            self.theme_labels[key] = caption
            column.addWidget(caption)
            appearance.addWidget(button, 1)
            self.themes[key] = button
        general.addLayout(appearance)

        self.section(general, "速查窗")
        self.option(general, "topmost", "保持在其他窗口上方")
        self.option(general, "show_on_start", "启动渡鸦时同时打开速查窗")

        self.section(general, "地图")
        language_row = QHBoxLayout()
        language_row.setSpacing(10)
        language_label = QLabel("据点名称语言")
        language_label.setObjectName("groupLabel")
        self.map_label_language = QComboBox()
        self.map_label_language.setAccessibleName("地图据点名称")
        language_label.setBuddy(self.map_label_language)
        for key, label in MAP_LABEL_LANGUAGES.items():
            self.map_label_language.addItem(label, key)
        self.map_label_language.setCurrentIndex(
            self.map_label_language.findData(preferences.options["map_label_language"])
        )
        self.map_label_language.currentIndexChanged.connect(self.save_map_label_language)
        language_row.addWidget(language_label)
        language_row.addWidget(self.map_label_language)
        language_row.addStretch()
        general.addLayout(language_row)

        self.section(general, "关于")
        about = QFrame()
        about.setObjectName("panel")
        about_layout = QHBoxLayout(about)
        about_layout.setContentsMargins(14, 11, 14, 11)
        about_layout.setSpacing(12)
        version = QLabel(f"RAVEN 渡鸦 · 版本 {__version__}（Beta）")
        version.setObjectName("subtitle")
        about_layout.addWidget(version)
        self.update_status = QLabel("")
        self.update_status.setObjectName("subtitle")
        about_layout.addWidget(self.update_status)
        self.check_updates_button = QPushButton("检查更新")
        self.check_updates_button.setObjectName("secondaryButton")
        self.check_updates_button.clicked.connect(self.check_updates_requested.emit)
        about_layout.addWidget(self.check_updates_button)
        about_layout.addStretch()
        self.uninstall_button = QPushButton("卸载渡鸦…")
        self.uninstall_button.setObjectName("dangerButton")
        self.uninstall_button.setToolTip("选择要清理的离线缓存、个人设置和程序文件，确认后退出渡鸦。")
        about_layout.addWidget(self.uninstall_button)
        general.addWidget(about)
        general.addStretch()

        keys = self.page(
            "快捷键",
            ("设置速查窗和地图图注的快捷键，录入后会自动应用。"
             if hunt_only else "选用猎杀对决板块时生效，录入后会自动应用。"),
        )
        self.shortcut_editors = {}
        self.shortcut_feedback = {}
        self.section(keys, "速查窗")
        self.add_shortcut_editor(keys, "hotkey", "显示或隐藏速查窗")
        self.section(keys, "地图图注")
        self.add_shortcut_editor(keys, "overlay_hotkey", "显示或隐藏地图图注")
        self.add_shortcut_editor(keys, "overlay_edit_hotkey", "编辑悬浮层")
        self.add_shortcut_editor(keys, "quick_mark_hotkey", "在鼠标位置添加临时标记")
        self.add_shortcut_editor(keys, "quick_mark_remove_hotkey", "删除鼠标附近临时标记")
        self.add_shortcut_editor(keys, "quick_mark_clear_hotkey", "清除当前地图全部临时标记")
        self.auto_map = QCheckBox("自动识别游戏地图（实验性）")
        self.auto_map.setChecked(preferences.options["overlay_auto_map"])
        keys.addWidget(self.auto_map)
        help_text = QLabel("若要开启自动识别功能，请确保游戏使用的打开地图的快捷键与渡鸦相同。"
                           )
        # "分别判断界面和地图身份。未识别不显示，确认非地图后自动复位。Esc 关闭，滚轮暂停至下次开图。滚轮监听不可用时仍可识别，缩放后请自行关图。失步时请关图后按 Esc 复位。\n"
        # "关闭自动识别、使用组合键或功能键时为纯手动模式。按键直接切换所选地图图层，不采样。请自行换图、关图和处理缩放。"
        # "自动模式需与游戏使用相同单键（如 Tab、M）。仅在 Hunt 前台按键时最多采样三次局部画面，不保存、不上传。"
        help_text.setWordWrap(True)
        help_text.setObjectName("subtitle")
        keys.addWidget(help_text)
        mode_row = QHBoxLayout()
        self.overlay_mode = QComboBox()
        self.overlay_mode.addItem("按一次显示，再按一次隐藏", "toggle")
        self.overlay_mode.addItem("按住显示，松开隐藏", "hold")
        self.overlay_mode.setCurrentIndex(self.overlay_mode.findData(preferences.options["overlay_key_mode"]))
        self.reset_overlay = QPushButton("复位同键状态")
        mode_row.addWidget(self.overlay_mode)
        mode_row.addWidget(self.reset_overlay)
        mode_row.addStretch()
        keys.addLayout(mode_row)
        self.recognition_status = QLabel()
        self.recognition_status.setWordWrap(True)
        keys.addWidget(self.recognition_status)
        self.sync_auto_map()
        self.auto_map.toggled.connect(self.save_auto_map)
        self.overlay_mode.currentIndexChanged.connect(self.save_auto_map)
        self.section(keys, "性能诊断（测试功能）",
                     "默认关闭，记录自动识别功能的日志信息，支持导出日志报告。"
                     )
        # 仅记录同键识别的耗时、地图代号、分数、边框特征和状态变化，不保存画面或键值。仅记录同键识别相关的耗时、地图代号、分数、边框特征及状态变化，不保存画面或键值，并支持选择目录后自动导出 CSV，默认关闭
        diagnostics_row = QHBoxLayout()
        self.diagnostic_toggle = QPushButton("开始记录…")
        self.diagnostic_export = QPushButton("导出副本…")
        for button in (self.diagnostic_toggle, self.diagnostic_export):
            button.setObjectName("toggle")
            button.setEnabled(False)
            diagnostics_row.addWidget(button)
        diagnostics_row.addStretch()
        keys.addLayout(diagnostics_row)
        self.diagnostic_info = QLabel("未记录 · 请先启用同键识别")
        self.diagnostic_info.setWordWrap(True)
        self.diagnostic_info.setTextFormat(Qt.TextFormat.PlainText)
        self.diagnostic_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        keys.addWidget(self.diagnostic_info)
        self.editor = self.shortcut_editors["hotkey"]
        self.feedback = self.shortcut_feedback["hotkey"]
        keys.addStretch()
        if cache:
            offline = self.page("离线资料", "Wiki 英文简介、卡面、特质图标和互动地图都会保存在本地，联网后只需补齐缺失内容。")
            self.section(offline, "缓存目录")
            panel = QFrame()
            panel.setObjectName("panel")
            inner = QVBoxLayout(panel)
            inner.setContentsMargins(14, 12, 14, 12)
            inner.setSpacing(9)
            caption = QLabel("当前目录")
            caption.setObjectName("groupLabel")
            inner.addWidget(caption)
            self.cache_path = QLabel()
            self.cache_path.setWordWrap(True)
            self.cache_path.setObjectName("subtitle")
            self.cache_path.setTextFormat(Qt.TextFormat.PlainText)
            self.cache_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            inner.addWidget(self.cache_path)
            folder_row = QHBoxLayout()
            folder_row.setSpacing(8)
            choose = QPushButton("选择目录…")
            choose.setObjectName("toggle")
            choose.clicked.connect(self.choose_cache_dir)
            folder_row.addWidget(choose)
            self.reset_cache_button = QPushButton("恢复默认")
            self.reset_cache_button.clicked.connect(self.reset_cache_dir)
            folder_row.addWidget(self.reset_cache_button)
            folder_row.addStretch()
            self.delete_cache_button = QPushButton("删除缓存…")
            self.delete_cache_button.setObjectName("dangerButton")
            self.delete_cache_button.clicked.connect(self.delete_cache)
            folder_row.addWidget(self.delete_cache_button)
            inner.addLayout(folder_row)
            self.folder_feedback = QLabel()
            self.folder_feedback.setWordWrap(True)
            self.folder_feedback.setObjectName("status")
            self.folder_feedback.setTextFormat(Qt.TextFormat.PlainText)
            inner.addWidget(self.folder_feedback)
            offline.addWidget(panel)
            self.refresh_cache_path()
            self.section(offline, "自动补齐")
            self.option(offline, "auto_cache", "启动时自动补齐缺失的 Wiki 英文简介")
            self.section(offline, "缓存内容")
            self.panel = CachePanel(cache, self)
            offline.addWidget(self.panel)
            offline.addStretch()
        translations = self.page("中文资料", "审阅社区译名与译文，冲突条目会集中列出以便逐条确认。")
        self.translations = TranslationPanel(cards, preferences)
        translations.addWidget(self.translations, 1)
        self.nav.setCurrentRow(0)
        self.fit_nav()
        preferences.option_changed.connect(self.sync_theme)
        preferences.option_changed.connect(self.sync_shortcut)

    def set_update_status(self, text: str) -> None:
        self.update_status.setText(text)

    def set_update_checking(self, checking: bool) -> None:
        self.check_updates_button.setEnabled(not checking)
        if checking:
            self.update_status.setText("正在检查更新…")

    def sync_shortcut(self, key: str) -> None:
        if key in ("overlay_auto_map", "overlay_hotkey", "overlay_key_mode"):
            self.sync_auto_map()
        editor = self.shortcut_editors.get(key)
        if editor is None:
            return
        label = str(self.preferences.options[key])
        current = editor.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        if current != label:
            editor.setKeySequence(QKeySequence(label))

    def save_theme(self, key) -> None:
        if key != self.preferences.options["theme"] and not self.preferences.set_option("theme", key):
            self.themes[self.preferences.options["theme"]].setChecked(True)

    def sync_theme(self, key: str) -> None:
        if key != "theme":
            return
        self.palette = PALETTES[self.preferences.options["theme"]]
        self.nav_style.colors = self.palette
        self.nav.viewport().update()
        if self.page_watermark is not None:
            self.page_watermark.setPixmap(wordmark(self.palette.text, 33))
        current = self.preferences.options["theme"]
        for name, label in self.theme_labels.items():
            label.setProperty("active", name == current)
            label.style().unpolish(label)
            label.style().polish(label)

    def fit_nav(self) -> None:
        """Grow the navigation to its items so a short list never scrolls."""
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setFixedHeight(self.nav.count() * self.nav_style.ROW_HEIGHT + 2 * self.nav.frameWidth())

    def save_map_label_language(self) -> None:
        key = "map_label_language"
        if not self.preferences.set_option(key, self.map_label_language.currentData()):
            with QSignalBlocker(self.map_label_language):
                self.map_label_language.setCurrentIndex(self.map_label_language.findData(self.preferences.options[key]))

    def page(self, title, description="", watermark=False):
        self.nav.addItem(title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layers = QVBoxLayout(content)
        layers.setContentsMargins(24, 16, 24, 18)
        layers.setSpacing(10)
        outer = QHBoxLayout()
        column = QWidget()
        column.setMaximumWidth(760)
        body = QVBoxLayout(column)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        body.addWidget(heading)
        if description:
            caption = QLabel(description)
            caption.setObjectName("pageDescription")
            caption.setWordWrap(True)
            body.addWidget(caption)
        outer.addWidget(column, 1)
        outer.addStretch()
        layers.addLayout(outer, 1)
        if watermark:
            logo = QLabel()
            logo.setObjectName("pageWatermark")
            logo.setAccessibleName("RAVEN")
            logo.setPixmap(wordmark(self.palette.text, 33))
            self.page_watermark = logo
            layers.addWidget(logo, 0, Qt.AlignmentFlag.AlignRight)
        scroll.setWidget(content)
        self.stack.addWidget(scroll)
        return body

    def section(self, layout, title, description="") -> None:
        if layout.count():
            layout.addSpacing(6)
            rule = QFrame()
            rule.setObjectName("rule")
            layout.addWidget(rule)
            layout.addSpacing(6)
        label = QLabel(title)
        label.setObjectName("sectionLabel")
        layout.addWidget(label)
        if description:
            hint = QLabel(description)
            hint.setObjectName("subtitle")
            hint.setWordWrap(True)
            layout.addWidget(hint)

    def option(self, layout, key, label):
        box = QCheckBox(label)
        self.boxes[key] = box
        box.setChecked(self.preferences.options[key])
        layout.addWidget(box)

        def save(value):
            if not self.preferences.set_option(key, value):
                with QSignalBlocker(box):
                    box.setChecked(self.preferences.options[key])

        box.toggled.connect(save)

    def add_shortcut_editor(self, layout, key: str, title: str) -> None:
        caption = QLabel(title)
        caption.setObjectName("groupLabel")
        layout.addWidget(caption)
        editor = ShortcutEdit()
        editor.set_shortcut_label(self.preferences.options[key])
        editor.setObjectName("shortcutEditor")
        editor.setAccessibleName(f"{title}的全局快捷键")
        editor.setMaximumSequenceLength(1)
        editor.setMinimumWidth(300)
        editor.setMaximumWidth(430)
        editor.setToolTip("支持 F1–F11、Ctrl / Alt 组合键、A–Z、0–9、Tab 单键和鼠标侧键 X1 / X2；单键和侧键不会独占。")
        self.shortcut_editors[key] = editor
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(editor, 1)
        reset = QPushButton("恢复默认")
        reset.setObjectName("shortcutReset")
        reset.setMinimumWidth(86)
        reset.clicked.connect(lambda: self.reset(key))
        row.addWidget(reset)
        row.addStretch(1)
        editor.shortcut_captured.connect(lambda key=key: self.apply(key))
        layout.addLayout(row)
        feedback = QLabel()
        feedback.setWordWrap(True)
        feedback.setObjectName("status")
        self.shortcut_feedback[key] = feedback
        layout.addWidget(feedback)

    def reset(self, key: str = "hotkey") -> None:
        default = HUNT_SHORTCUTS[key]
        self.shortcut_editors[key].set_shortcut_label(default)
        self.apply(key)

    def sync_auto_map(self):
        options = self.preferences.options
        enabled = options["overlay_auto_map"]
        with QSignalBlocker(self.auto_map), QSignalBlocker(self.overlay_mode):
            self.auto_map.setChecked(enabled)
            self.overlay_mode.setCurrentIndex(self.overlay_mode.findData(options["overlay_key_mode"]))
        active = auto_map_active(options)
        self.overlay_mode.setEnabled(active)
        self.reset_overlay.setEnabled(active)

    def save_auto_map(self):
        enabled = self.auto_map.isChecked()
        options = self.preferences.options
        if enabled != options["overlay_auto_map"]:
            if not self.preferences.set_option("overlay_auto_map", enabled):
                self.recognition_status.setText("无法保存同键设置。")
        elif not self.preferences.set_option("overlay_key_mode", self.overlay_mode.currentData()):
            self.recognition_status.setText("无法保存响应模式。")
        self.sync_auto_map()

    def apply(self, key: str = "hotkey") -> None:
        label = self.shortcut_editors[key].shortcut_label()
        try:
            codes = shortcut_codes(label)
        except ValueError:
            self.shortcut_editors[key].set_shortcut_label(self.preferences.options[key])
            self.shortcut_feedback[key].setText("组合无效，请按说明重新录入。")
            return
        if shortcut_conflicts(self.preferences.options, key, codes, HUNT_SHORTCUTS):
            self.shortcut_editors[key].set_shortcut_label(self.preferences.options[key])
            self.shortcut_feedback[key].setText("与渡鸦的另一个快捷键重复，请换一个组合。")
            return
        if key == "overlay_hotkey":
            self.overlay_shortcut_requested.emit(label)
        elif key == "overlay_edit_hotkey":
            self.overlay_edit_shortcut_requested.emit(label)
        elif key in ("quick_mark_hotkey", "quick_mark_remove_hotkey", "quick_mark_clear_hotkey"):
            self.map_shortcut_requested.emit(key, label)
        else:
            self.shortcut_requested.emit(label)

    def caches_busy(self) -> bool:
        return bool(
            (self.cache and (self.cache.queue or self.cache.pending_items))
            or (self.images and (self.images.pending or self.images.is_batching()))
            or (self.maps and self.maps.any_pending())
        )

    def refresh_cache_path(self) -> None:
        root = self.preferences.cache_root
        self.cache_path.setText(str(root))
        self.cache_path.setToolTip(str(root))
        self.reset_cache_button.setEnabled(root != self.preferences.default_cache_root)

    def choose_cache_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择缓存目录", str(self.preferences.cache_root))
        if folder:
            self.request_cache_dir(Path(folder))

    def reset_cache_dir(self) -> None:
        self.request_cache_dir(self.preferences.default_cache_root)

    def request_cache_dir(self, folder: Path) -> None:
        if self.caches_busy():
            self.folder_feedback.setText("缓存任务正在进行，请完成后再更换目录。")
            return
        try:
            target = folder.expanduser().resolve()
        except (OSError, RuntimeError) as error:
            self.folder_feedback.setText(f"无法使用该目录。\n{error}")
            return
        try:
            root = self.preferences.cache_root.resolve()
            if target == root:
                self.folder_feedback.setText("已在使用该目录。")
                return
            has_cache = bool(cache_paths(root, self.cache, self.images, self.maps))
        except (OSError, RuntimeError):
            has_cache = True
        if not has_cache:
            self.apply_cache_dir(target)
            return

        dialog = QMessageBox(QMessageBox.Icon.Question, "更换缓存目录", "", parent=self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"要将离线资料复制到新目录吗？\n{target}")
        dialog.setInformativeText("迁移会保留原目录里的文件。仅切换会使用新目录中已有的缓存。")
        migrate = dialog.addButton("迁移并切换", QMessageBox.ButtonRole.AcceptRole)
        switch = dialog.addButton("仅切换", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton(QMessageBox.StandardButton.Cancel).setText("取消")
        dialog.setDefaultButton(migrate)
        dialog.exec()
        selected = dialog.clickedButton()
        dialog.deleteLater()
        if selected in (migrate, switch):
            self.apply_cache_dir(target, migrate=selected is migrate)

    def apply_cache_dir(self, folder: Path, *, migrate: bool = False) -> bool:
        if self.caches_busy():
            self.folder_feedback.setText("缓存任务正在进行，请完成后再更换目录。")
            return False
        try:
            target = folder.expanduser().resolve()
            value = "" if target == self.preferences.default_cache_root.resolve() else str(target)
            target.mkdir(parents=True, exist_ok=True)
            with TemporaryFile(dir=target):
                pass
            if self.images:
                cache_entry_exists(target / "images", stat.S_ISDIR)
            if self.maps:
                cache_entry_exists(target / "maps", stat.S_ISDIR)
            migration = nullcontext()
            if migrate:
                source = self.preferences.cache_root.resolve()
                files = cache_paths(source, self.cache, self.images, self.maps)
                migration = copy_cache_files(source, target, files)
            with migration:
                if not self.preferences.set_option("cache_dir", value):
                    raise OSError("无法保存设置，请检查用户数据目录的写入权限。")
        except (OSError, RuntimeError) as error:
            self.folder_feedback.setText(f"缓存目录切换失败。\n{error}")
            return False
        self.reload_caches(self.preferences.cache_root)
        self.refresh_cache_path()
        self.folder_feedback.setText("缓存已复制并切换目录。" if migrate else "缓存目录已切换。")
        return True

    def delete_cache(self) -> None:
        if self.caches_busy():
            self.folder_feedback.setText("缓存任务正在进行，请完成后再删除缓存。")
            return
        try:
            root = self.preferences.cache_root.resolve()
            files = cache_paths(root, self.cache, self.images, self.maps)
        except (OSError, RuntimeError) as error:
            self.folder_feedback.setText(f"无法读取缓存。\n{error}")
            return
        if not files:
            self.reload_caches(self.preferences.cache_root)
            self.folder_feedback.setText("当前目录没有可删除的缓存。")
            return

        dialog = QMessageBox(QMessageBox.Icon.Warning, "删除缓存", "", parent=self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"确定删除此目录中的 {len(files)} 个离线缓存文件吗？\n{root}")
        dialog.setInformativeText("删除后可重新下载离线资料。")
        delete = dialog.addButton("删除缓存", QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
        cancel.setText("取消")
        dialog.setDefaultButton(cancel)
        dialog.exec()
        confirmed = dialog.clickedButton() is delete
        dialog.deleteLater()
        if not confirmed:
            return
        if self.caches_busy():
            self.folder_feedback.setText("缓存任务正在进行，请完成后再删除缓存。")
            return

        removed = 0
        try:
            for relative in files:
                path = root / relative
                if cache_entry_exists(path.parent, stat.S_ISDIR) and cache_entry_exists(path, stat.S_ISREG):
                    path.unlink(missing_ok=True)
                    removed += 1
        except OSError as error:
            message = f"已删除 {removed} 个缓存文件。清理未完成，可以重试。\n{error}"
        else:
            message = f"已删除 {removed} 个缓存文件。"
        self.reload_caches(self.preferences.cache_root)
        self.folder_feedback.setText(message)

    def reload_caches(self, root: Path) -> None:
        self.cache.set_folder(root)
        if self.images:
            self.images.set_folder(root / "images")
        if self.maps:
            self.maps.set_folder(root / "maps")
