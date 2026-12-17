import stat
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryFile

from PySide6.QtCore import QEvent, Qt, QSize, Signal, QSignalBlocker
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup, QSizePolicy,
    QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QListWidget, QMessageBox,
    QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from . import __version__
from .cache_files import cache_entry_exists, cache_paths, copy_cache_files
from .cache_panel import CachePanel
from .catalog_view import EntryBanner
from .hotkey import HUNT_SHORTCUTS, shortcut_codes, shortcut_conflicts
from .watcher import default_screenshot_directory
from .library import MAP_LABEL_LANGUAGES, THEMES
from .theme import PALETTES, glyph, wordmark
from .translation_editor import TranslationPanel

NAV_ICONS = {"常规": "sliders", "快捷键": "keyboard", "离线资料": "layers", "中文资料": "book"}


class ShortcutEdit(QKeySequenceEdit):
    """QKeySequenceEdit 把 Tab 当成切换焦点的键，这里改成录成快捷键。"""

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

    def __init__(self, preferences, cache, cards, images=None, maps=None):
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
        self.nav.setIconSize(QSize(16, 16))
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.nav, 0, Qt.AlignmentFlag.AlignTop)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.currentRowChanged.connect(self.sync_nav_icons)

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
        hint = QLabel("切换后立即应用到互动地图，离线状态下同样生效。")
        hint.setObjectName("subtitle")
        hint.setWordWrap(True)
        general.addWidget(hint)
        self.section(general, "塔科夫截图目录", "小地图监听此目录中的新截图。")
        self.screenshot_dir_label = QLabel()
        self.screenshot_dir_label.setTextFormat(Qt.TextFormat.PlainText)
        self.screenshot_dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.screenshot_dir_label.setWordWrap(True)
        general.addWidget(self.screenshot_dir_label)
        directory_actions = QHBoxLayout()
        choose = QPushButton("选择目录…")
        choose.clicked.connect(self.choose_screenshot_dir)
        directory_actions.addWidget(choose)
        reset = QPushButton("恢复自动")
        reset.clicked.connect(lambda: self.save_screenshot_dir(""))
        directory_actions.addWidget(reset)
        directory_actions.addStretch()
        general.addLayout(directory_actions)
        self.screenshot_dir_feedback = QLabel()
        self.screenshot_dir_feedback.setObjectName("status")
        general.addWidget(self.screenshot_dir_feedback)
        self.sync_screenshot_dir("tarkov", "screenshot_dir")
        preferences.module_option_changed.connect(self.sync_screenshot_dir)
        general.addStretch()
        version = QLabel(f"RAVEN 渡鸦 · 版本 {__version__}（Beta）")
        version.setObjectName("subtitle")
        version.setAlignment(Qt.AlignmentFlag.AlignRight)
        general.addWidget(version)

        keys = self.page("快捷键", "快捷键在渡鸦选中猎杀对决板块时生效，与其他程序的快捷键冲突时请更换组合。")
        self.shortcut_editors = {}
        self.shortcut_feedback = {}
        self.section(keys, "速查窗")
        self.add_shortcut_editor(keys, "hotkey", "显示或隐藏速查窗")
        self.section(keys, "悬浮图层")
        self.add_shortcut_editor(keys, "overlay_hotkey", "显示或隐藏悬浮图层")
        self.editor = self.shortcut_editors["hotkey"]
        self.feedback = self.shortcut_feedback["hotkey"]
        hint = QLabel("点击输入框，按下新快捷键后点「应用」。支持 F1–F11、Ctrl / Alt 加字母或数字（可搭配 Shift），"
                      "也支持 A–Z、0–9、Tab 单键。单键不会独占，游戏里仍能输入该键；在渡鸦的输入框里打字不会触发。")
        hint.setWordWrap(True)
        hint.setObjectName("subtitle")
        keys.addWidget(hint)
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
            hint = QLabel("切换目录不会移动已有文件，可先选择目录再迁移或重新下载。")
            hint.setWordWrap(True)
            hint.setObjectName("subtitle")
            inner.addWidget(hint)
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
        self.sync_nav_icons()
        self.fit_nav()
        preferences.option_changed.connect(self.sync_theme)
        preferences.option_changed.connect(self.sync_shortcut)

    def sync_screenshot_dir(self, module: str, key: str) -> None:
        if (module, key) != ("tarkov", "screenshot_dir"):
            return
        folder = self.preferences.module_option(module, key)
        self.screenshot_dir_label.setText(folder or f"自动 · {default_screenshot_directory()}")
        self.screenshot_dir_feedback.clear()

    def choose_screenshot_dir(self) -> None:
        current = self.preferences.module_option("tarkov", "screenshot_dir")
        folder = QFileDialog.getExistingDirectory(self, "选择截图目录", current or str(default_screenshot_directory()))
        if folder:
            self.save_screenshot_dir(folder)

    def save_screenshot_dir(self, folder: str) -> None:
        if len(folder) > 512:
            self.screenshot_dir_feedback.setText("目录路径过长，请选择其他目录。")
        elif not self.preferences.set_module_option("tarkov", "screenshot_dir", folder):
            self.screenshot_dir_feedback.setText("无法保存截图目录。")
        else:
            self.screenshot_dir_feedback.clear()

    def sync_shortcut(self, key: str) -> None:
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
        self.sync_nav_icons()
        if self.page_watermark is not None:
            self.page_watermark.setPixmap(wordmark(self.palette.text, 33))
        current = self.preferences.options["theme"]
        for name, label in self.theme_labels.items():
            label.setProperty("active", name == current)
            label.style().unpolish(label)
            label.style().polish(label)

    def fit_nav(self) -> None:
        """Grow the navigation to its items so a short list never scrolls."""
        rows = sum(max(self.nav.sizeHintForRow(index), 28) for index in range(self.nav.count()))
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setFixedHeight(rows + 2 * self.nav.frameWidth())

    def sync_nav_icons(self) -> None:
        current = self.nav.currentRow()
        for index in range(self.nav.count()):
            item = self.nav.item(index)
            name = NAV_ICONS.get(item.text())
            if not name:
                continue
            color = self.palette.accent if index == current else self.palette.muted
            item.setIcon(glyph(name, color))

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
        editor = ShortcutEdit(QKeySequence(self.preferences.options[key]))
        editor.setAccessibleName(f"{title}的全局快捷键")
        editor.setMaximumSequenceLength(1)
        self.shortcut_editors[key] = editor
        row = QHBoxLayout()
        row.addWidget(editor, 1)
        reset = QPushButton("恢复默认")
        reset.clicked.connect(lambda: self.reset(key))
        row.addWidget(reset)
        apply = QPushButton("应用")
        apply.setObjectName("toggle")
        apply.clicked.connect(lambda: self.apply(key))
        row.addWidget(apply)
        layout.addLayout(row)
        feedback = QLabel()
        feedback.setWordWrap(True)
        feedback.setObjectName("status")
        self.shortcut_feedback[key] = feedback
        layout.addWidget(feedback)

    def reset(self, key: str = "hotkey") -> None:
        default = HUNT_SHORTCUTS[key]
        self.shortcut_editors[key].setKeySequence(QKeySequence(default))
        self.apply(key)

    def apply(self, key: str = "hotkey") -> None:
        label = self.shortcut_editors[key].keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        try:
            codes = shortcut_codes(label)
        except ValueError:
            self.shortcut_feedback[key].setText("组合无效，请按说明重新录入。")
            return
        if shortcut_conflicts(self.preferences.options, key, codes, HUNT_SHORTCUTS):
            self.shortcut_feedback[key].setText("与渡鸦的另一个快捷键重复，请换一个组合。")
            return
        signal = self.overlay_shortcut_requested if key == "overlay_hotkey" else self.shortcut_requested
        signal.emit(label)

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
