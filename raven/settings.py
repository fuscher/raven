import stat
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryFile

from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtGui import QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QListWidget, QMessageBox,
    QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from . import ASSETS_DIR
from .cache_files import cache_entry_exists, cache_paths, copy_cache_files
from .cache_panel import CachePanel
from .hotkey import HOTKEY_LABEL, OVERLAY_HOTKEY_LABEL, shortcut_codes
from .library import MAP_LABEL_LANGUAGES
from .translation_editor import TranslationPanel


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
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(12)
        self.nav = QListWidget()
        self.nav.setObjectName("entries")
        self.nav.setAccessibleName("设置分类")
        self.nav.setFixedWidth(142)
        layout.addWidget(self.nav)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)

        general = self.page("常规")
        self.option(general, "topmost", "速查窗保持置顶")
        self.option(general, "show_on_start", "启动渡鸦时同时显示速查窗")
        language_row = QHBoxLayout()
        language_label = QLabel("地图据点名称")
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
        general.addStretch()
        wordmark = QPixmap(str(ASSETS_DIR / "raven-logo.png"))
        if not wordmark.isNull():
            logo = QLabel()
            logo.setAccessibleName("RAVEN")
            logo.setPixmap(wordmark.scaledToHeight(33, Qt.TransformationMode.SmoothTransformation))
            general.addWidget(logo, alignment=Qt.AlignmentFlag.AlignRight)

        keys = self.page("快捷键")
        self.shortcut_editors = {}
        self.shortcut_feedback = {}
        self.add_shortcut_editor(keys, "hotkey", "显示或隐藏速查窗")
        self.add_shortcut_editor(keys, "overlay_hotkey", "显示或隐藏悬浮图层")
        self.editor = self.shortcut_editors["hotkey"]
        self.feedback = self.shortcut_feedback["hotkey"]
        hint = QLabel("点击输入框，按下新组合后点「应用」。\n支持 F1–F11，或 Ctrl / Alt 加字母、数字。可搭配 Shift。")
        hint.setWordWrap(True)
        hint.setObjectName("subtitle")
        keys.addWidget(hint)
        keys.addStretch()
        if cache:
            offline = self.page("离线资料")
            offline.addWidget(QLabel("缓存目录"))
            self.cache_path = QLabel()
            self.cache_path.setWordWrap(True)
            self.cache_path.setObjectName("subtitle")
            self.cache_path.setTextFormat(Qt.TextFormat.PlainText)
            self.cache_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            offline.addWidget(self.cache_path)
            folder_row = QHBoxLayout()
            choose = QPushButton("选择目录…")
            choose.clicked.connect(self.choose_cache_dir)
            folder_row.addWidget(choose)
            self.reset_cache_button = QPushButton("恢复默认")
            self.reset_cache_button.clicked.connect(self.reset_cache_dir)
            folder_row.addWidget(self.reset_cache_button)
            self.delete_cache_button = QPushButton("删除缓存…")
            self.delete_cache_button.clicked.connect(self.delete_cache)
            folder_row.addWidget(self.delete_cache_button)
            folder_row.addStretch()
            offline.addLayout(folder_row)
            hint = QLabel("此目录存放 Wiki 英文简介、牌面、特质图标和互动地图。")
            hint.setWordWrap(True)
            hint.setObjectName("subtitle")
            offline.addWidget(hint)
            self.folder_feedback = QLabel()
            self.folder_feedback.setWordWrap(True)
            self.folder_feedback.setObjectName("status")
            self.folder_feedback.setTextFormat(Qt.TextFormat.PlainText)
            offline.addWidget(self.folder_feedback)
            self.refresh_cache_path()
            self.option(offline, "auto_cache", "启动时自动补齐缺失的 Wiki 英文简介")
            self.panel = CachePanel(cache, self)
            offline.addWidget(self.panel)
            offline.addStretch()
        translations = self.page("中文资料")
        self.translations = TranslationPanel(cards, preferences)
        translations.addWidget(self.translations, 1)
        self.nav.setCurrentRow(0)

    def save_map_label_language(self) -> None:
        key = "map_label_language"
        if not self.preferences.set_option(key, self.map_label_language.currentData()):
            with QSignalBlocker(self.map_label_language):
                self.map_label_language.setCurrentIndex(self.map_label_language.findData(self.preferences.options[key]))

    def page(self, title):
        self.nav.addItem(title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(18, 10, 18, 16)
        body.setSpacing(18)
        heading = QLabel(title)
        heading.setObjectName("name")
        body.addWidget(heading)
        scroll.setWidget(content)
        self.stack.addWidget(scroll)
        return body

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
        layout.addWidget(QLabel(title))
        editor = QKeySequenceEdit(QKeySequence(self.preferences.options[key]))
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
        default = OVERLAY_HOTKEY_LABEL if key == "overlay_hotkey" else HOTKEY_LABEL
        self.shortcut_editors[key].setKeySequence(QKeySequence(default))
        self.apply(key)

    def apply(self, key: str = "hotkey") -> None:
        label = self.shortcut_editors[key].keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        try:
            codes = shortcut_codes(label)
        except ValueError:
            self.shortcut_feedback[key].setText("组合无效，请按说明重新录入。")
            return
        other = "hotkey" if key == "overlay_hotkey" else "overlay_hotkey"
        if codes == shortcut_codes(self.preferences.options[other]):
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
