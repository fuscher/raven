from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtGui import QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QListWidget,
    QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from . import ASSETS_DIR
from .cache_panel import CachePanel
from .hotkey import HOTKEY_LABEL, shortcut_codes
from .translation_editor import TranslationPanel


class SettingsPage(QWidget):
    shortcut_requested = Signal(str)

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
        general.addStretch()
        wordmark = QPixmap(str(ASSETS_DIR / "raven-logo.png"))
        if not wordmark.isNull():
            logo = QLabel()
            logo.setAccessibleName("RAVEN")
            logo.setPixmap(wordmark.scaledToHeight(33, Qt.TransformationMode.SmoothTransformation))
            general.addWidget(logo, alignment=Qt.AlignmentFlag.AlignRight)

        keys = self.page("快捷键")
        keys.addWidget(QLabel("显示或隐藏速查窗"))
        self.editor = QKeySequenceEdit(QKeySequence(preferences.options["hotkey"]))
        self.editor.setAccessibleName("显示或隐藏速查窗的全局快捷键")
        self.editor.setMaximumSequenceLength(1)
        row = QHBoxLayout()
        row.addWidget(self.editor, 1)
        reset = QPushButton("恢复默认")
        reset.clicked.connect(self.reset)
        row.addWidget(reset)
        apply = QPushButton("应用")
        apply.setObjectName("toggle")
        apply.clicked.connect(self.apply)
        row.addWidget(apply)
        keys.addLayout(row)
        hint = QLabel("点击输入框，按下新组合后点「应用」。\n支持 F1–F11，或 Ctrl / Alt 加字母、数字。可搭配 Shift。")
        hint.setWordWrap(True)
        hint.setObjectName("subtitle")
        keys.addWidget(hint)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setObjectName("status")
        keys.addWidget(self.feedback)
        keys.addStretch()
        if cache:
            offline = self.page("离线资料")
            offline.addWidget(QLabel("缓存目录"))
            self.cache_path = QLabel()
            self.cache_path.setWordWrap(True)
            self.cache_path.setObjectName("subtitle")
            self.cache_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            offline.addWidget(self.cache_path)
            folder_row = QHBoxLayout()
            choose = QPushButton("选择目录…")
            choose.clicked.connect(self.choose_cache_dir)
            folder_row.addWidget(choose)
            self.reset_cache_button = QPushButton("恢复默认")
            self.reset_cache_button.clicked.connect(self.reset_cache_dir)
            folder_row.addWidget(self.reset_cache_button)
            folder_row.addStretch()
            offline.addLayout(folder_row)
            hint = QLabel("资料文本、牌面、图标与地图都保存在此目录。更换目录不会移动已有文件。")
            hint.setWordWrap(True)
            hint.setObjectName("subtitle")
            offline.addWidget(hint)
            self.folder_feedback = QLabel()
            self.folder_feedback.setWordWrap(True)
            self.folder_feedback.setObjectName("status")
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

    def reset(self):
        self.editor.setKeySequence(QKeySequence(HOTKEY_LABEL))
        self.apply()

    def apply(self):
        label = self.editor.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        try:
            shortcut_codes(label)
        except ValueError:
            self.feedback.setText("组合无效，请按上方说明重新录入。")
            return
        self.shortcut_requested.emit(label)

    def caches_busy(self) -> bool:
        return bool(
            (self.cache and (self.cache.queue or self.cache.pending_items))
            or (self.images and (self.images.pending or self.images.is_batching()))
            or (self.maps and self.maps.pending)
        )

    def refresh_cache_path(self) -> None:
        root = self.preferences.cache_root
        self.cache_path.setText(str(root))
        self.cache_path.setToolTip(str(root))
        self.reset_cache_button.setEnabled(root != self.preferences.default_cache_root)

    def choose_cache_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择缓存目录", str(self.preferences.cache_root))
        if folder:
            self.apply_cache_dir(Path(folder))

    def reset_cache_dir(self) -> None:
        self.apply_cache_dir(self.preferences.default_cache_root)

    def apply_cache_dir(self, folder: Path) -> bool:
        if self.caches_busy():
            self.folder_feedback.setText("缓存任务正在进行，请完成后再更换目录。")
            return False
        target = folder.expanduser()
        probe = target / f".raven-write-{uuid4().hex}"
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as error:
            self.folder_feedback.setText(f"无法使用该目录：{error}")
            return False
        try:
            target = target.resolve()
            value = "" if target == self.preferences.default_cache_root.resolve() else str(target)
        except OSError as error:
            self.folder_feedback.setText(f"无法使用该目录：{error}")
            return False
        if not self.preferences.set_option("cache_dir", value):
            self.folder_feedback.setText("无法保存设置，请检查用户数据目录的写入权限。")
            return False
        root = self.preferences.cache_root
        if self.cache:
            self.cache.set_folder(root)
        if self.images:
            self.images.set_folder(root / "images")
        if self.maps:
            self.maps.set_folder(root / "maps")
        self.refresh_cache_path()
        self.folder_feedback.setText("缓存目录已切换。原有文件不会自动移动。")
        return True
