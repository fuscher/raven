from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtGui import QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QListWidget,
    QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from . import ASSETS_DIR
from .cache_panel import CachePanel
from .hotkey import HOTKEY_LABEL, shortcut_codes
from .translation_editor import TranslationPanel


class SettingsPage(QWidget):
    shortcut_requested = Signal(str)

    def __init__(self, preferences, cache, cards):
        super().__init__()
        self.preferences = preferences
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
