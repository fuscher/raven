import stat
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryFile

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QTimer, QRectF, Qt, QSize, Signal, QSignalBlocker, QVariantAnimation
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QGridLayout, QSizePolicy, QSlider,
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QListWidget,
    QPushButton, QScrollArea, QStackedWidget, QStyle, QStyleOptionFrame, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from . import __version__
from .cache_files import cache_entry_exists, cache_paths, copy_cache_files
from .cache_panel import CachePanel, SettingsCheckBox
from .catalog_view import EntryBanner, font
from .dialogs import MessageDialog, RavenDialog
from .hotkey import HUNT_SHORTCUTS, auto_map_active, shortcut_codes, shortcut_conflicts
from .library import MAP_LABEL_LANGUAGES, THEMES, UPDATE_MODES
from .quick_mark_ui import BadgeStyle
from .quick_marks import MARK_SIZE_DEFAULT, MARK_SIZES, MARK_SIZE_STEP
from .status_mark import system_animations_enabled
from .theme import PALETTES, glyph, wordmark
from .titlebar import SegmentedTabBar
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
        self.saved_check = QLabel(self)
        self.saved_check.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.saved_check.hide()
        self._capture_timer = QTimer(self)
        self._capture_timer.setSingleShot(True)
        self._capture_timer.setInterval(50)
        self._capture_timer.timeout.connect(self.shortcut_captured.emit)
        if self._display_line is not None:
            self._display_line.installEventFilter(self)
            self._display_line.setTextMargins(6, 0, 20, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.saved_check.setGeometry(self.width() - 22, (self.height() - 16) // 2, 16, 16)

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
            self._capture_timer.start()
            event.accept()
            return True
        return super().event(event)


class CacheLocation(QLineEdit):
    """Elide the middle until focused, keeping the complete path selectable."""

    def paintEvent(self, event):
        if self.hasFocus() or self.hasSelectedText():
            return super().paintEvent(event)
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, self)
        rect.adjust(2, 0, -2, 0)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, rect.width())
        with QPainter(self) as painter:
            self.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelLineEdit, option, painter, self)
            painter.setPen(self.palette().text().color())
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


class InlineNotice(QLabel):
    """An empty status takes no space in its settings group."""

    def __init__(self, style="subtitle"):
        super().__init__()
        self.setObjectName(style)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.hide()

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


class MarkSizePreview(QWidget):
    def __init__(self):
        super().__init__()
        self.badge = BadgeStyle(self)
        self.setFixedHeight(46)
        self.setMinimumWidth(168)
        self.setAccessibleName("临时标记预览，编号 1、12、128")

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setFont(self.badge.font())
            for offset, number in zip((-54, 0, 54), ("1", "12", "128")):
                self.badge.draw(painter, QPointF(self.width() // 2 + offset, self.height() // 2), number)


class SettingsPage(QWidget):
    overlay_shortcut_requested = Signal(str)
    overlay_edit_shortcut_requested = Signal(str)
    map_shortcut_requested = Signal(str, str)
    check_updates_requested = Signal()

    def __init__(self, preferences, cache, cards, images=None, maps=None, *, hunt_only=False):
        super().__init__()
        self.setObjectName("settingsPage")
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

        general = self.page("常规", watermark=True)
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
        language_row.addStretch()
        language_row.addWidget(self.map_label_language)
        general.addLayout(language_row)
        self.build_mark_size(general)

        self.section(general, "关于")
        about_layout = QHBoxLayout()
        version = QLabel(f"RAVEN 渡鸦 · 版本 {__version__}")
        version.setObjectName("settingVersion")
        version.setWordWrap(True)
        version.setMinimumWidth(180)
        about_layout.addWidget(version)
        about_layout.addWidget(self.badge("Beta"))
        about_layout.addStretch()
        self.check_updates_button = QPushButton("检查更新")
        self.check_updates_button.setObjectName("secondaryButton")
        self.check_updates_button.clicked.connect(self.check_updates_requested.emit)
        about_layout.addWidget(self.check_updates_button)
        general.addLayout(about_layout)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("软件更新"))
        mode_row.addStretch()
        self.update_mode = QComboBox()
        for key, label in UPDATE_MODES.items():
            self.update_mode.addItem(label, key)
        self.update_mode.setCurrentIndex(self.update_mode.findData(preferences.options["update_mode"]))
        self.update_mode.setToolTip("退出时更新：后台下载并校验，正常退出后安装。游戏在前台时暂停下载。")
        self.update_mode.currentIndexChanged.connect(self.save_update_mode)
        mode_row.addWidget(self.update_mode)
        general.addLayout(mode_row)
        self.update_status = InlineNotice()
        general.addWidget(self.update_status)
        footer = QHBoxLayout()
        legal_label = QLabel("Qt / PySide6 / Shiboken6 · LGPLv3")
        legal_label.setObjectName("fieldHint")
        legal_label.setWordWrap(True)
        footer.addWidget(legal_label)
        self.licenses_button = QPushButton("开源许可")
        self.licenses_button.setObjectName("quietButton")
        self.licenses_button.setAccessibleName("资料署名与开源许可")
        self.licenses_button.clicked.connect(self.show_licenses)
        footer.addWidget(self.licenses_button)
        footer.addStretch()
        self.uninstall_button = QPushButton("卸载渡鸦…")
        self.uninstall_button.setObjectName("quietDanger")
        self.uninstall_button.setToolTip("选择要清理的离线缓存、个人设置和程序文件，确认后退出渡鸦。")
        footer.addWidget(self.uninstall_button)
        general.addLayout(footer)
        general.addStretch()

        keys = self.page("快捷键")
        self.shortcut_editors = {}
        self.shortcut_notes = {}
        self.shortcut_feedback = {}
        self.reset_buttons = {}
        self.success_timers = {}
        self.section(keys, "地图悬浮层")
        self.add_shortcut_editor(keys, "overlay_hotkey", "显示 / 隐藏",
                                 hint="显示或隐藏地图悬浮层，建议与游戏内地图快捷键一致",
                                 note="建议与游戏内地图快捷键一致")
        self.add_shortcut_editor(keys, "overlay_edit_hotkey", "编辑悬浮层")
        self.section(keys, "临时标记")
        self.add_shortcut_editor(keys, "quick_mark_hotkey", "添加标记", "在鼠标位置添加临时标记")
        self.add_shortcut_editor(keys, "quick_mark_remove_hotkey", "删除附近标记", "删除鼠标附近的临时标记")
        self.add_shortcut_editor(keys, "quick_mark_clear_hotkey", "清除当前地图标记", "清除当前地图的全部临时标记")
        self.section(keys, "地图识别")
        auto_row = QHBoxLayout()
        self.auto_map = SettingsCheckBox("后台自动识别游戏地图")
        self.auto_map.setToolTip("显示快捷键需与游戏地图键相同，支持 Tab、字母或数字。")
        auto_row.addWidget(self.auto_map)
        auto_row.addWidget(self.badge("实验性"))
        auto_row.addStretch()
        keys.addLayout(auto_row)
        self.mode_controls = QWidget()
        mode_row = QHBoxLayout(self.mode_controls)
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.addWidget(QLabel("响应方式"), 1)
        self.overlay_mode = SegmentedTabBar(self.palette)
        self.overlay_mode.setObjectName("responseMode")
        self.overlay_mode.setAccessibleName("响应方式")
        self.overlay_mode.setDrawBase(False)
        self.overlay_mode.setUsesScrollButtons(False)
        self.overlay_mode.setExpanding(False)
        self.overlay_mode.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for label, mode, hint in (("切换", "toggle", "按一次显示，再按一次隐藏"),
                                  ("按住", "hold", "按住显示，松开隐藏")):
            index = self.overlay_mode.addTab(label)
            self.overlay_mode.setTabData(index, mode)
            self.overlay_mode.setTabToolTip(index, hint)
        self.reset_overlay = QPushButton("复位状态")
        self.reset_overlay.setToolTip("游戏与悬浮层显示不同步时，关闭游戏地图后点击复位。")
        mode_row.addWidget(self.overlay_mode)
        mode_row.addWidget(self.reset_overlay)
        keys.addWidget(self.mode_controls)
        self.recognition_status = InlineNotice()
        keys.addWidget(self.recognition_status)
        self.sync_auto_map()
        self.auto_map.toggled.connect(self.save_auto_map)
        self.overlay_mode.currentChanged.connect(self.save_auto_map)
        self.overlay_mode.setToolTip("切换：再次按键隐藏。按住：松开按键隐藏。")

        self.diagnostic_header = QPushButton("性能诊断")
        self.diagnostic_header.setObjectName("diagnosticHeader")
        self.diagnostic_header.setCheckable(True)
        keys.addSpacing(4)
        keys.addWidget(self.diagnostic_header)
        self.diagnostic_body = QWidget()
        details = QVBoxLayout(self.diagnostic_body)
        details.setContentsMargins(0, 0, 0, 0)
        diagnostics_row = QHBoxLayout()
        self.diagnostic_toggle = QPushButton("开始记录…")
        self.diagnostic_export = QPushButton("导出副本…")
        for button in (self.diagnostic_toggle, self.diagnostic_export):
            button.setEnabled(False)
            diagnostics_row.addWidget(button)
        diagnostics_row.addStretch()
        details.addLayout(diagnostics_row)
        self.diagnostic_info = InlineNotice()
        self.diagnostic_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details.addWidget(self.diagnostic_info)
        # InlineNotice.setText shows the label, so it must already have a parent.
        self.diagnostic_info.setText("未记录")
        keys.addWidget(self.diagnostic_body)
        self.diagnostic_body.hide()
        self.diagnostic_header.setToolTip("记录识别性能并导出报告，不保存游戏画面。")
        self.diagnostic_header.toggled.connect(self.diagnostic_body.setVisible)
        self.diagnostic_header.toggled.connect(self.sync_icons)
        self.sync_icons()
        keys.addStretch()
        if cache:
            offline = self.page("离线资料")
            self.section(offline, "缓存目录")
            folder_row = QHBoxLayout()
            self.cache_path = CacheLocation()
            self.cache_path.setObjectName("cacheLocation")
            self.cache_path.setAccessibleName("缓存目录")
            self.cache_path.setReadOnly(True)
            self.cache_path.setMinimumWidth(0)
            folder_row.addWidget(self.cache_path, 1)
            choose = QPushButton("更改…")
            choose.setAccessibleName("更改缓存目录")
            choose.clicked.connect(self.choose_cache_dir)
            folder_row.addWidget(choose)
            offline.addLayout(folder_row)
            actions = QHBoxLayout()
            self.reset_cache_button = QPushButton("恢复默认目录")
            self.reset_cache_button.setObjectName("quietButton")
            self.reset_cache_button.clicked.connect(self.reset_cache_dir)
            actions.addWidget(self.reset_cache_button)
            actions.addStretch()
            self.delete_cache_button = QPushButton("删除缓存…")
            self.delete_cache_button.setObjectName("quietDanger")
            self.delete_cache_button.clicked.connect(self.delete_cache)
            actions.addWidget(self.delete_cache_button)
            offline.addLayout(actions)
            self.folder_feedback = InlineNotice()
            offline.addWidget(self.folder_feedback)
            self.refresh_cache_path()
            self.section(offline, "Wiki 英文简介")
            self.option(offline, "auto_cache", "启动时补齐缺失的英文简介")
            self.panel = CachePanel(cache, self)
            offline.addWidget(self.panel)
            offline.addStretch()
        translations = self.page("中文资料")
        self.translations = TranslationPanel(cards, preferences)
        translations.addWidget(self.translations, 1)
        self.nav.setCurrentRow(0)
        self.fit_nav()
        preferences.option_changed.connect(self.sync_theme)
        preferences.option_changed.connect(self.sync_shortcut)

    def save_update_mode(self):
        if not self.preferences.set_option("update_mode", self.update_mode.currentData()):
            with QSignalBlocker(self.update_mode):
                self.update_mode.setCurrentIndex(self.update_mode.findData(self.preferences.options["update_mode"]))
            self.set_update_status("无法保存更新设置")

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
        if editor.shortcut_label() != label:
            editor.set_shortcut_label(label)
        self.update_reset_icon(key)

    def save_theme(self, key) -> None:
        if key != self.preferences.options["theme"] and not self.preferences.set_option("theme", key):
            self.themes[self.preferences.options["theme"]].setChecked(True)

    def sync_theme(self, key: str) -> None:
        if key != "theme":
            return
        self.palette = PALETTES[self.preferences.options["theme"]]
        self.nav_style.colors = self.palette
        self.overlay_mode.set_colors(self.palette)
        self.sync_icons()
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

    def build_mark_size(self, general):
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(0)
        label = QLabel("临时标记大小")
        label.setObjectName("groupLabel")
        grid.addWidget(label, 0, 0)
        self.mark_size = QSlider(Qt.Horizontal)
        self.mark_size.setAccessibleName(label.text())
        label.setBuddy(self.mark_size)
        # One slider position per allowed value, including during mouse drags.
        self.mark_size.setRange(0, len(MARK_SIZES) - 1)
        self.mark_size.setPageStep(2)
        grid.addWidget(self.mark_size, 0, 1)
        grid.setColumnStretch(1, 1)
        self.mark_percent = QLabel()
        self.mark_percent.setMinimumWidth(42)
        self.mark_percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(self.mark_percent, 0, 2)
        self.mark_reset = QPushButton()
        self.mark_reset.setObjectName("settingReset")
        self.mark_reset.setAccessibleName("恢复临时标记默认大小")
        self.mark_reset.setToolTip(f"恢复默认 · {MARK_SIZE_DEFAULT}%")
        self.mark_reset.setFixedSize(30, 30)
        grid.addWidget(self.mark_reset, 0, 3)
        self.mark_preview = MarkSizePreview()
        grid.addWidget(self.mark_preview, 1, 1)
        general.addLayout(grid)
        self.mark_size.valueChanged.connect(self.mark_size_changed)
        self.mark_size.sliderReleased.connect(self.save_mark_size)
        self.mark_reset.clicked.connect(lambda: self.mark_size.setValue(MARK_SIZES.index(MARK_SIZE_DEFAULT)))
        self.preferences.option_changed.connect(self.sync_mark_size)
        self.sync_mark_size("quick_mark_size")

    def sync_mark_size(self, key):
        if key == "quick_mark_size":
            with QSignalBlocker(self.mark_size):
                self.mark_size.setValue(MARK_SIZES.index(self.preferences.options[key]))
            self.preview_mark_size()

    def preview_mark_size(self):
        percent = MARK_SIZES[self.mark_size.value()]
        self.mark_percent.setText(f"{percent}%")
        self.mark_size.setAccessibleDescription(f"{percent}% · 每档 {MARK_SIZE_STEP}%")
        self.mark_preview.badge.size_scale = percent / 100
        self.mark_preview.update()
        self.mark_reset.setEnabled(percent != MARK_SIZE_DEFAULT)

    def mark_size_changed(self):
        self.preview_mark_size()
        if self.mark_size.isSliderDown():
            self.preferences.quick_mark_size_preview.emit(MARK_SIZES[self.mark_size.value()])
        else:
            self.save_mark_size()

    def save_mark_size(self):
        percent = MARK_SIZES[self.mark_size.value()]
        key = "quick_mark_size"
        if percent != self.preferences.options[key] and not self.preferences.set_option(key, percent):
            self.sync_mark_size(key)
            self.preferences.quick_mark_size_preview.emit(self.preferences.options[key])

    def save_map_label_language(self) -> None:
        key = "map_label_language"
        if not self.preferences.set_option(key, self.map_label_language.currentData()):
            with QSignalBlocker(self.map_label_language):
                self.map_label_language.setCurrentIndex(self.map_label_language.findData(self.preferences.options[key]))

    def show_licenses(self):
        from PySide6.QtWidgets import QPlainTextEdit

        root = Path(__file__).resolve().parent.parent
        if not (root / "ATTRIBUTION.md").is_file():
            # Wheel installs keep PEP 639 license documents under .dist-info.
            from importlib.metadata import PackageNotFoundError, distribution
            try:
                files = distribution("raven").files or ()
                root = next((Path(f.locate()).parent for f in files
                             if str(f).endswith(".dist-info/licenses/ATTRIBUTION.md")), root)
            except PackageNotFoundError:
                pass
        files = [root / name for name in ("ATTRIBUTION.md", "THIRD_PARTY_NOTICES.md", "LICENSE")]
        files.extend(sorted((root / "licenses").glob("*.txt")))
        dialog = RavenDialog(self, "版权与开源许可")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.resize(680, 500)
        choices = QComboBox()
        choices.addItems(["游戏素材与资料署名", "第三方组件与源码获取", "RAVEN 源码 · Apache-2.0"])
        choices.addItems([item.stem for item in files[3:]])
        body = QPlainTextEdit()
        body.setReadOnly(True)
        body.setAccessibleName("许可正文")

        def display(index):
            try:
                body.setPlainText(files[index].read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError):
                body.setPlainText(f"无法读取 {files[index].name}，请检查发行包是否完整。")

        choices.currentIndexChanged.connect(display)
        display(0)
        dialog.body.addWidget(choices)
        dialog.body.addWidget(body, 1)
        dialog.open()

    def page(self, title, watermark=False):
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
        body.setSpacing(7)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        body.addWidget(heading)
        outer.addWidget(column, 1)
        outer.setAlignment(Qt.AlignmentFlag.AlignLeft)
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

    @staticmethod
    def badge(text):
        badge = QLabel(text)
        badge.setObjectName("badge")
        badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return badge

    def section(self, layout, title):
        if layout.count() > 1:
            rule = QFrame()
            rule.setObjectName("rule")
            rule.setFixedHeight(1)
            layout.addSpacing(3)
            layout.addWidget(rule)
        label = QLabel(title)
        label.setObjectName("sectionLabel")
        layout.addWidget(label)

    def option(self, layout, key, label):
        box = SettingsCheckBox(label)
        self.boxes[key] = box
        box.setChecked(self.preferences.options[key])
        layout.addWidget(box)

        def save(value):
            if not self.preferences.set_option(key, value):
                with QSignalBlocker(box):
                    box.setChecked(self.preferences.options[key])

        box.toggled.connect(save)

    def add_shortcut_editor(self, layout, key: str, title: str, hint="", note="") -> None:
        row = QHBoxLayout()
        row.setSpacing(8)
        caption = QLabel(title)
        caption.setToolTip(hint)
        row.addWidget(caption, 1)
        editor = ShortcutEdit()
        editor.set_shortcut_label(self.preferences.options[key])
        editor.setObjectName("shortcutEditor")
        editor.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        editor.setAccessibleName(f"{hint or title}的全局快捷键")
        editor.setMaximumSequenceLength(1)
        editor.setMinimumWidth(160)
        editor.setMaximumWidth(210)
        editor.setFixedHeight(34)
        editor.setToolTip("按键后自动应用。支持 F1–F11、Ctrl / Alt 组合键、字母、数字、Tab 和鼠标侧键 X1 / X2。")
        caption.setBuddy(editor)
        self.shortcut_editors[key] = editor
        row.addWidget(editor, 2)
        reset = QPushButton()
        reset.setObjectName("settingReset")
        reset.setFixedSize(30, 30)
        reset.setAccessibleName(f"恢复{title}默认快捷键")
        reset.setToolTip(f"恢复默认 · {HUNT_SHORTCUTS[key]}")
        reset.clicked.connect(lambda: self.reset(key))
        self.reset_buttons[key] = reset
        row.addWidget(reset)
        editor.shortcut_captured.connect(lambda: self.apply(key))
        layout.addLayout(row)
        if note:
            note_label = QLabel(note)
            note_label.setObjectName("subtitle")
            note_label.setWordWrap(True)
            layout.addWidget(note_label)
            self.shortcut_notes[key] = note_label
        feedback = InlineNotice("shortcutError")
        self.shortcut_feedback[key] = feedback
        layout.addWidget(feedback)
        timer = QTimer(editor)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self.update_reset_icon(key))
        self.success_timers[key] = timer

    def update_reset_icon(self, key):
        changed = self.preferences.options[key] != HUNT_SHORTCUTS[key]
        color = self.palette.accent if changed else self.palette.muted
        self.reset_buttons[key].setIcon(glyph("reset", color))
        editor = self.shortcut_editors[key]
        saved = self.success_timers[key].isActive()
        editor.setProperty("saved", saved)
        editor.saved_check.setPixmap(glyph("check", self.palette.success).pixmap(16, 16))
        editor.saved_check.setVisible(saved)
        editor.saved_check.raise_()
        editor.style().unpolish(editor)
        editor.style().polish(editor)

    def sync_icons(self):
        self.mark_reset.setIcon(glyph("reset", self.palette.muted))
        self.mark_preview.badge.palette = self.palette
        self.mark_preview.update()
        for key in self.reset_buttons:
            self.update_reset_icon(key)
        icon = "chevron-down" if self.diagnostic_header.isChecked() else "chevron"
        self.diagnostic_header.setIcon(glyph(icon, self.palette.muted))

    def shortcut_result(self, key, error="", *, changed=False):
        self.shortcut_feedback[key].setText(error)
        self.shortcut_editors[key].setAccessibleDescription(error)
        timer = self.success_timers[key]
        timer.stop()
        if changed and not error:
            timer.start(1500)
        self.update_reset_icon(key)

    def reset(self, key: str) -> None:
        default = HUNT_SHORTCUTS[key]
        self.shortcut_editors[key].set_shortcut_label(default)
        self.apply(key)

    def sync_auto_map(self):
        options = self.preferences.options
        enabled = options["overlay_auto_map"]
        with QSignalBlocker(self.auto_map), QSignalBlocker(self.overlay_mode):
            self.auto_map.setChecked(enabled)
            self.overlay_mode.setCurrentIndex(1 if options["overlay_key_mode"] == "hold" else 0)
            self.overlay_mode.sync_indicator()
        active = auto_map_active(options)
        was_active = not self.mode_controls.isHidden()
        self.mode_controls.setEnabled(active)
        self.mode_controls.setVisible(active)
        if not enabled:
            self.recognition_status.setText("")
        elif not active:
            self.recognition_status.setText("当前为手动模式。请改用游戏地图单键，如 Tab 或 M。")
        elif not was_active:
            self.recognition_status.setText("")

    def show_recognition_status(self, text):
        if auto_map_active(self.preferences.options):
            self.recognition_status.setText(text)

    def save_auto_map(self):
        enabled = self.auto_map.isChecked()
        options = self.preferences.options
        if enabled != options["overlay_auto_map"]:
            saved = self.preferences.set_option("overlay_auto_map", enabled)
        else:
            mode = self.overlay_mode.tabData(self.overlay_mode.currentIndex())
            saved = self.preferences.set_option("overlay_key_mode", mode)
        if not saved:
            self.sync_auto_map()
            self.recognition_status.setText("无法保存地图识别设置。")

    def apply(self, key: str) -> None:
        label = self.shortcut_editors[key].shortcut_label()
        try:
            codes = shortcut_codes(label)
        except ValueError:
            self.shortcut_editors[key].set_shortcut_label(self.preferences.options[key])
            self.shortcut_result(key, "不支持此按键，请重新录入。")
            return
        if shortcut_conflicts(self.preferences.options, key, codes, HUNT_SHORTCUTS):
            self.shortcut_editors[key].set_shortcut_label(self.preferences.options[key])
            self.shortcut_result(key, "与其他快捷键重复，请重新录入。")
            return
        if key == "overlay_hotkey":
            self.overlay_shortcut_requested.emit(label)
        elif key == "overlay_edit_hotkey":
            self.overlay_edit_shortcut_requested.emit(label)
        else:
            self.map_shortcut_requested.emit(key, label)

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
        self.cache_path.setCursorPosition(0)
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

        dialog = MessageDialog(
            self, "更换缓存目录", f"要将离线资料复制到新目录吗？\n{target}",
            detail="迁移会保留原目录里的文件。仅切换会使用新目录中已有的缓存。",
            icon="question",
            buttons=(("取消", "reject"), ("仅切换", "action"), ("迁移并切换", "accept")),
            default="accept",
        )
        dialog.exec()
        selected = dialog.clicked_role
        dialog.deleteLater()
        if selected in ("accept", "action"):
            self.apply_cache_dir(target, migrate=selected == "accept")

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

        dialog = MessageDialog(
            self, "删除缓存", f"确定删除此目录中的 {len(files)} 个离线缓存文件吗？\n{root}",
            detail="删除后可重新下载离线资料。", icon="warning",
            buttons=(("取消", "reject"), ("删除缓存", "destructive")),
            default="reject",
        )
        dialog.exec()
        confirmed = dialog.clicked_role == "destructive"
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
