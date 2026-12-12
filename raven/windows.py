from html import escape
from math import cos, pi, sin
from urllib.parse import quote

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QListWidget,
    QMenu,
    QTextBrowser,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .images import ImageCache
from .library import CATEGORY_TREE, Card, Preferences
from .map_page import MapPage
from .settings import SettingsPage
from .titlebar import CornerGrip, TitleBar
from .wiki import WikiCache
from .wiki_map import WikiMapCache

TRAIT_SECTIONS = ("猎人特质", "活动特质", "历史特质")
IMAGE_GROUPS = {
    "tarot": ("塔罗牌", ("塔罗牌",), "牌面"),
    "traits": ("特质", TRAIT_SECTIONS, "图标"),
}

STYLE = """
QWidget { background: #1d2023; color: #f3ede0; font-size: 14px; }
QWidget#titleBar { background: #272a2d; }
QLabel#titleEmblem { background: transparent; }
QFrame#titleBarDivider { background: #66584d; border: 0; }
QLabel#titleBarLabel { background: transparent; color: #d8c8b6; font-size: 12px; }
QPushButton#captionButton, QPushButton#captionClose {
    background: transparent; border: 1px solid transparent; border-radius: 0; padding: 0;
}
QPushButton#captionButton:hover { background: #45413e; }
QPushButton#captionClose:hover { background: #a3353a; color: white; }
QPushButton#captionButton:focus, QPushButton#captionClose:focus { border-color: #d6a77d; }
QFrame#card { background: #272a2d; border: 1px solid #454441;
              border-left: 3px solid #c4926e; border-radius: 5px; }
QFrame#card QLabel, QLabel#status, QLabel#shortcut { background: transparent; }
QLabel#entrySources { font-size: 12px; }
QLabel#name { font-size: 22px; font-weight: bold; }
QLabel#mapTitle { font-weight: bold; }
QLabel#subtitle, QLabel#shortcut, QLabel#details { color: #bdb5a9; }
QLabel#status { color: #eab991; }
QLabel#artworkPreview { border: 1px dashed #565451; border-radius: 5px;
                        color: #bdb5a9; font-size: 12px; padding: 8px; }
QLabel#artworkPreview[cached="true"] { border-style: solid; border-color: #6d5c4d; }
QLabel#artworkPreview:focus { border-color: #d6a77d; }
QPushButton, QLineEdit, QComboBox, QPlainTextEdit, QToolButton { background: #303338; border: 1px solid #565451;
                         border-radius: 5px; padding: 7px 10px; }
QPushButton:hover, QToolButton:hover { background: #3d3e42; }
QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QToolButton:focus { border-color: #d6a77d; }
QPushButton:checked { background: #46372d; color: #ffddbd; border-color: #b08463; }
QPushButton#toggle { background: #c4926e; color: #191715; font-weight: bold; }
QPushButton#toggle:hover, QPushButton#toggle:focus { background: #e0b18b; }
QPushButton#settingsButton { padding: 0; }
QPushButton#settingsButton:focus { border-color: #d6a77d; }
QPushButton#pagerButton { padding: 0; font-size: 17px; }
QPushButton#articleLanguage { padding: 4px 9px; }
QToolButton#compactCategory { min-width: 0; padding: 3px 6px; }
QToolButton#mapLegendDisclosure { padding: 0; margin: 2px 0;
    background: #353338; border-color: #565451; }
QToolButton#mapLegendDisclosure:checked, QToolButton#mapLegendDisclosure:hover { background: #4b3a30; }
QToolButton#mapLegendDisclosure:focus { border-color: #d6a77d; }
QPushButton:disabled { color: #827d75; border-color: #404043; }
QMenu { background: #303338; border: 1px solid #565451; padding: 4px; }
QMenu::item { padding: 6px 28px 6px 10px; border-radius: 4px; }
QMenu::item:selected { background: #574437; }
QMenu::item:disabled { color: #827d75; }
QMenu::separator { height: 1px; background: #454441; margin: 4px 6px; }
QTabWidget::pane { border: 0; top: 0; }
QTabBar::tab { color: #bdb5a9; padding: 6px 14px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #f3ede0; border-bottom-color: #c4926e; }
QComboBox { min-width: 86px; }
QCheckBox { spacing: 10px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #85796e; border-radius: 4px; }
QCheckBox::indicator:checked { background: #deb28e; border: 4px solid #674e3b; width: 10px; height: 10px; }
QCheckBox::indicator:hover { border-color: #edc6a2; }
QComboBox QAbstractItemView { selection-background-color: #574437; }
QTextBrowser { background: transparent; border: 0; }
QTextBrowser#translationComparison { background: #272a2d; border: 1px solid #454441; border-radius: 4px; }
QTableWidget#translationConflicts { selection-background-color: #46372d; selection-color: #ffddbd; }
QTableWidget#translationConflicts::indicator { width: 14px; height: 14px;
    border: 1px solid #9f8d7e; border-radius: 3px; }
QTableWidget#translationConflicts::indicator:checked { background: #deb28e;
    border: 3px solid #674e3b; width: 10px; height: 10px; }
QListWidget#entries::item { padding: 6px 12px; border-radius: 4px; }
QListWidget#entries::item:hover:!selected { background: #333639; }
QListWidget#entries::item:selected { background: #594233; }
QListWidget, QListView#mapSuggestions, QTreeWidget#mapLegend { background: #272a2d; border: 1px solid #454441;
    border-radius: 4px; outline: 0; }
QListWidget::item, QListView#mapSuggestions::item, QTreeWidget#mapLegend::item { padding: 4px 6px; }
QListWidget::item:selected, QListView#mapSuggestions::item:selected, QTreeWidget#mapLegend::item:selected {
    background: #46372d; color: #ffddbd; }
QListWidget QScrollBar:vertical, QTreeWidget#mapLegend QScrollBar:vertical,
QScrollBar#mapSuggestionScroll { background: #272a2d; width: 9px; }
QListWidget QScrollBar::handle:vertical, QTreeWidget#mapLegend QScrollBar::handle:vertical, QScrollBar#mapSuggestionScroll::handle {
    background: #6e6559; min-height: 20px; border-radius: 3px; }
QListWidget QScrollBar::add-line:vertical, QListWidget QScrollBar::sub-line:vertical,
QTreeWidget#mapLegend QScrollBar::add-line:vertical, QTreeWidget#mapLegend QScrollBar::sub-line:vertical,
QScrollBar#mapSuggestionScroll::add-line, QScrollBar#mapSuggestionScroll::sub-line {
    height: 0; }
QListWidget QScrollBar::add-page:vertical, QListWidget QScrollBar::sub-page:vertical,
QTreeWidget#mapLegend QScrollBar::add-page:vertical, QTreeWidget#mapLegend QScrollBar::sub-page:vertical,
QScrollBar#mapSuggestionScroll::add-page, QScrollBar#mapSuggestionScroll::sub-page {
    background: none; }
"""


class WindowLayout(QVBoxLayout):
    def hasHeightForWidth(self) -> bool:
        # The window uses an explicit minimum. Tab contents wrap inside its available area.
        return False


class SettingsButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("settingsButton")
        self.setAccessibleName("设置")
        self.setToolTip("设置")
        self.setCheckable(True)
        self.setFixedSize(34, 32)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        pen = QPen(self.palette().buttonText().color(), 1.4)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        points = []
        for tooth in range(8):
            for offset, radius in ((-0.5, 6.3), (-0.24, 6.3), (-0.19, 8.1),
                                   (0.19, 8.1), (0.24, 6.3)):
                angle = (tooth + offset) * pi / 4
                points.append(QPointF(radius * cos(angle), radius * sin(angle)))
        painter.drawPolygon(QPolygonF(points))
        painter.drawEllipse(QPointF(), 2.5, 2.5)


class ImagePreview(QLabel):
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("artworkPreview")
        self.setAccessibleName("卡面预览")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setFixedWidth(156)
        self.setFixedHeight(180)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class CategoryButton(QToolButton):
    """两级分类菜单；未选择任何分类时表示显示全部资料。"""

    changed = Signal()

    def __init__(self, tree=CATEGORY_TREE, parent=None):
        super().__init__(parent)
        self._selected: tuple[str, tuple[str, ...]] | None = None
        self._actions = []
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.setAccessibleName("资料分类")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        menu = QMenu(self)
        for label, children in tree:
            if children:
                submenu = menu.addMenu(label)
                for child_label, sections in children:
                    self._add_action(submenu, child_label, sections)
            else:
                self._add_action(menu, label, (label,))
        self.setMenu(menu)
        self._sync()

    def _add_action(self, menu, label: str, sections) -> None:
        action = menu.addAction(label)
        action.setData((label, tuple(sections)))
        action.triggered.connect(lambda checked=False, action=action: self._activate(action))
        self._actions.append(action)

    @property
    def selected_sections(self) -> tuple[str, ...] | None:
        return self._selected[1] if self._selected else None

    @property
    def selected_label(self) -> str:
        return self._selected[0] if self._selected else ""

    def set_category(self, label: str | None) -> None:
        """选择分类；再次选择同一分类则取消筛选，传空值也回到全部分类。"""
        if not label:
            self.clear()
            return
        for action in self._actions:
            data = action.data()
            if data[0] == label:
                if self._selected == data:
                    self.clear()
                else:
                    self._selected = data
                    self._sync()
                    self.changed.emit()
                return
        raise ValueError(f"未知分类：{label}")

    def clear(self) -> None:
        if self._selected is None:
            return
        self._selected = None
        self._sync()
        self.changed.emit()

    def _activate(self, action) -> None:
        data = action.data()
        self._selected = None if self._selected == data else data
        self._sync()
        self.changed.emit()

    def _sync(self) -> None:
        for action in self._actions:
            data = action.data()
            action.setText(("✓ " if self._selected == data else "") + data[0])
        if self._selected:
            label = self._selected[0]
            self.setText(label)
            self.setToolTip(f"当前分类：{label}\n再次点击当前分类可取消筛选")
        else:
            self.setText("全部分类")
            self.setToolTip("全部分类\n点击选择分类")


class ReferenceWindow(QWidget):
    def __init__(self, cards: list[Card], preferences: Preferences, compact: bool = False,
                 cache: WikiCache | None = None, images: ImageCache | None = None,
                 maps: WikiMapCache | None = None):
        super().__init__()
        self.cards = cards
        self.cache = cache
        self.images = images
        self.maps = maps
        self.batch_state: dict[str, tuple[int, int]] = {}
        self.preferences = preferences
        self.compact = compact
        self.settings_key = "floating" if compact else "main"
        self.setWindowTitle("RAVEN 渡鸦 · 速查" if compact else "RAVEN 渡鸦")
        if compact:
            self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, preferences.options["topmost"])
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.setMinimumSize(340, 380)
            self.resize(390, 410)
        else:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            self.setMinimumSize(660, 480)
            self.resize(910, 620)

        frame = WindowLayout(self)
        frame.setContentsMargins(0, 0, 0, 0)
        frame.setSpacing(0)
        self.title_bar = TitleBar(self, "关闭速查窗" if compact else "关闭")
        frame.addWidget(self.title_bar)
        divider = QFrame()
        divider.setObjectName("titleBarDivider")
        divider.setFixedHeight(1)
        frame.addWidget(divider)
        content = QWidget()
        frame.addWidget(content, 1)
        layout = QVBoxLayout(content)
        margins = (12, 12, 12, 12) if compact else (16, 8, 16, 10)
        layout.setContentsMargins(*margins)
        layout.setSpacing(6)

        self.tabs = QTabWidget()
        self.window_button = QPushButton("隐藏" if compact else "打开速查窗")
        self.window_button.setObjectName("toggle")
        if not compact:
            actions = QWidget()
            action_row = QHBoxLayout(actions)
            action_row.setContentsMargins(0, 0, 0, 0)
            action_row.setSpacing(8)
            self.window_button.setFixedHeight(32)
            self.settings_button = SettingsButton()
            action_row.addWidget(self.window_button)
            action_row.addWidget(self.settings_button)
            self.tabs.setCornerWidget(actions)
            if cache:
                cache.changed.connect(self.update_cache)
            if images:
                images.changed.connect(self.update_images)
                images.failed.connect(self.image_failed)
                images.batch_progress.connect(self.batch_progress)
                images.batch_finished.connect(self.batch_finished)
        else:
            self.window_button.setFixedSize(60, 32)
            self.tabs.setCornerWidget(self.window_button)

        layout.addWidget(self.tabs, 1)
        library = QWidget()
        library_layout = QVBoxLayout(library)
        library_layout.setContentsMargins(0, 6 if compact else 8, 0, 0)
        self.tabs.addTab(library, "资料")

        self.search = QLineEdit()
        self.search.setAccessibleName("搜索资料")
        self.search.setPlaceholderText("搜索名称、类型或别名")
        self.search.setClearButtonEnabled(True)
        self.favorites_only = QPushButton("仅收藏")
        self.favorites_only.setCheckable(True)
        search_row = QHBoxLayout()
        self.section = CategoryButton()
        if compact:
            self.section.setObjectName("compactCategory")
            self.section.setFixedWidth(104)
            self.search.setPlaceholderText("搜索资料")
            for control in (self.section, self.search, self.favorites_only):
                control.setFixedHeight(30)
        search_row.addWidget(self.section)
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.favorites_only)
        library_layout.addLayout(search_row)

        self.entries = QListWidget()
        self.entries.setObjectName("entries")
        self.entries.setAccessibleName("搜索结果")
        self.entries.setFixedWidth(176)
        self.entries.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.entries.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.entries.setVisible(not compact)
        body = QHBoxLayout()
        body.setSpacing(12)
        library_layout.addLayout(body, 1)
        body.addWidget(self.entries)
        self.card = QFrame()
        self.card.setObjectName("card")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(16, 12, 16, 12)
        card_layout.setSpacing(6 if compact else 10)
        title_row = QHBoxLayout()
        self.name = QLabel()
        self.name.setObjectName("name")
        self.name.setWordWrap(True)
        title_row.addWidget(self.name)
        title_row.addStretch()
        self.favorite_button = QPushButton()
        self.favorite_button.setCheckable(True)
        self.favorite_button.setMinimumWidth(84)
        title_row.addWidget(self.favorite_button)
        card_layout.addLayout(title_row)

        self.subtitle = QLabel()
        self.subtitle.setObjectName("subtitle")
        self.subtitle.setWordWrap(True)
        if compact:
            card_layout.addWidget(self.subtitle)
        else:
            language_row = QHBoxLayout()
            language_row.addWidget(self.subtitle)
            language_row.addStretch()
            self.artwork = QLabel()
            self.artwork.setTextFormat(Qt.TextFormat.RichText)
            self.artwork.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                                 Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
            self.artwork.setOpenExternalLinks(True)
            self.artwork.setToolTip("在浏览器打开 Wiki 图片页及其版权说明")
            language_row.addWidget(self.artwork)
            languages = QButtonGroup(self)
            chinese = QPushButton("中文")
            self.english = QPushButton("English")
            for button in (chinese, self.english):
                button.setObjectName("articleLanguage")
                button.setCheckable(True)
                languages.addButton(button)
                language_row.addWidget(button)
            chinese.setChecked(True)
            self.english.toggled.connect(self.update_cache)
            card_layout.addLayout(language_row)
        self.reader = QTextBrowser()
        self.reader.setOpenExternalLinks(True)
        if compact:
            card_layout.addWidget(self.reader, 1)
        else:
            detail_row = QHBoxLayout()
            detail_row.setSpacing(12)
            self.preview = ImagePreview()
            self.preview.clicked.connect(self.fetch_image)
            self.preview.hide()
            detail_row.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
            detail_row.addWidget(self.reader, 1)
            card_layout.addLayout(detail_row, 1)
        if not compact:
            self.sources = QLabel()
            self.sources.setObjectName("entrySources")
            self.sources.setTextFormat(Qt.TextFormat.RichText)
            self.sources.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                                 Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
            self.sources.setOpenExternalLinks(True)
            self.sources.setWordWrap(True)
            self.sources.setAlignment(Qt.AlignmentFlag.AlignRight)
            card_layout.addWidget(self.sources)
        body.addWidget(self.card, 1)
        self.empty = QLabel()
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("subtitle")
        body.addWidget(self.empty, 1)

        self.map_page = MapPage(preferences, compact, maps=maps)
        self.tabs.addTab(self.map_page, "标记" if compact else "地图")
        if not compact:
            self.settings = SettingsPage(preferences, cache, cards, images=images, maps=maps)
            settings_index = self.tabs.addTab(self.settings, "设置")
            self.tabs.setTabVisible(settings_index, False)
            self.previous_tab = 0
            self.settings_button.toggled.connect(self.toggle_settings)
            self.tabs.currentChanged.connect(
                lambda index: self.settings_button.setChecked(index == settings_index)
            )
        preferences.option_changed.connect(self.apply_option)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("status")
        self.status.hide()
        layout.addWidget(self.status)
        self.shortcut = QLabel()
        self.shortcut.setWordWrap(True)
        self.shortcut.setObjectName("shortcut")
        footer = QHBoxLayout()
        footer.addWidget(self.shortcut, 1)
        if compact:
            self.pager = QWidget()
            pager_row = QHBoxLayout(self.pager)
            pager_row.setContentsMargins(0, 0, 0, 0)
            pager_row.setSpacing(5)
            self.counter = QLabel()
            self.counter.setObjectName("subtitle")
            self.counter.setMinimumWidth(44)
            self.counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.page_buttons = []
            for label, step, name in (("‹", -1, "上一条"), ("›", 1, "下一条")):
                button = QPushButton(label)
                button.setObjectName("pagerButton")
                button.setFixedSize(27, 25)
                button.setAccessibleName(name)
                button.setToolTip(name)
                button.clicked.connect(lambda checked, n=step: self.navigate(n))
                pager_row.addWidget(button)
                self.page_buttons.append(button)
                if step < 0:
                    pager_row.addWidget(self.counter)
            footer.addWidget(self.pager)
            self.tabs.currentChanged.connect(lambda index: self.pager.setVisible(index == 0))
        size_grip = CornerGrip(self)
        self.title_bar.maximized_changed.connect(size_grip.setHidden)
        footer.addWidget(size_grip, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(footer)

        self.active_card: Card | None = None
        self.entries.currentRowChanged.connect(self.display)
        self.section.changed.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.favorites_only.toggled.connect(self.refresh)
        self.favorite_button.clicked.connect(self.toggle_favorite)
        self.preferences.favorites_changed.connect(self.refresh)
        self.preferences.translation_changed.connect(self.update_translation)
        self.preferences.save_failed.connect(self.show_status)
        self.refresh()
        if cache and not compact:
            self.update_cache()
        self.restore_position()

    def toggle_settings(self, opened: bool) -> None:
        if opened:
            if self.tabs.currentWidget() is not self.settings:
                self.previous_tab = self.tabs.currentIndex()
                self.tabs.setCurrentWidget(self.settings)
        elif self.tabs.currentWidget() is self.settings:
            self.tabs.setCurrentIndex(self.previous_tab)

    def apply_option(self, key):
        if self.compact and key == "topmost":
            visible = self.isVisible()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.preferences.options[key])
            if visible:
                self.show()

    def set_hotkey_available(self, available: bool) -> None:
        label = self.preferences.options["hotkey"]
        self.shortcut.setVisible(available or not self.compact)
        if available:
            description = f"{label}  显示或隐藏速查窗"
            self.shortcut.setText(label if self.compact else description)
            self.shortcut.setToolTip(description)
        else:
            self.shortcut.setText(f"{label} 注册失败，请在设置中更换快捷键。")

    def refresh(self) -> None:
        query = self.search.text()
        favorites_only = self.favorites_only.isChecked()
        sections = self.section.selected_sections
        self.matches = [
            c for c in self.cards if c.matches(query)
            and (sections is None or any(section in c.filter_sections for section in sections))
            and (not favorites_only or c.id in self.preferences.favorites)
        ]
        row = self.matches.index(self.active_card) if self.active_card in self.matches else 0
        self.entries.blockSignals(True)
        self.entries.clear()
        self.entries.addItems([c.name + ("   ★" if c.id in self.preferences.favorites else "")
                               for c in self.matches])
        self.entries.setCurrentRow(row)
        self.entries.blockSignals(False)
        self.entries.setVisible(not self.compact and bool(self.matches))
        self.display(self.entries.currentRow())

    def navigate(self, step):
        if self.matches:
            self.entries.setCurrentRow((self.entries.currentRow() + step) % len(self.matches))

    def update_cache(self):
        if self.active_card:
            self.render(self.active_card)

    def display(self, row):
        self.active_card = self.matches[row] if row >= 0 else None
        if self.compact:
            self.counter.setText(f"{row + 1} / {len(self.matches)}")
            for button in self.page_buttons:
                button.setEnabled(len(self.matches) > 1)
        card = self.active_card
        self.card.setVisible(card is not None)
        self.empty.setVisible(card is None)
        if card is None:
            self.empty.setText("没有匹配的收藏" if self.favorites_only.isChecked()
                               else "未找到资料，试试其他名称或分类")
            return
        self.name.setText(card.name)
        self.subtitle.setText(f"{card.english_name}   ·   {card.section}")
        self.render(card)
        saved = card.id in self.preferences.favorites
        self.favorite_button.setChecked(saved)
        self.favorite_button.setText("取消收藏" if saved else "收藏")

    def update_translation(self, card_id):
        if self.active_card and self.active_card.id == card_id:
            self.render(self.active_card)

    def render(self, card):
        card = self.preferences.translated_card(card)
        summary = escape(card.summary).replace("\n", "<br>")
        body = f'<p style="line-height:135%">{summary}</p>'
        if not self.compact:
            page = "https://huntshowdown.wiki.gg/wiki/" + quote(card.wiki_page)
            self.artwork.setVisible(bool(card.wiki_image))
            if card.wiki_image:
                image_path = quote(card.wiki_image.replace(" ", "_"), safe=":")
                _label, noun = self.group_text(self.image_group(card))
                self.artwork.setText(f'<a style="color:#eab991" '
                                     f'href="https://huntshowdown.wiki.gg/wiki/{image_path}">Wiki {noun} ↗</a>')
            anchor = f"#{quote(card.wiki_anchor)}" if card.wiki_anchor else ""
            item = self.cache.cached_item(card) if self.cache else None
            english_url = page + anchor
            if self.english.isChecked():
                if item:
                    english_url = f'{page}?oldid={item["revision"]}{anchor}'
                    intro = escape(item["text"]).replace("\n", "<br>")
                    body = f'<p style="line-height:145%">{intro}</p>'
                else:
                    body = ('<p style="color:#bdb5a9">这条资料还没有英文缓存。'
                            '可在「设置 → 离线资料」更新所属板块，或打开右下角的 Wiki 原文。</p>')
            else:
                notes = escape(card.notes).replace("\n", "<br>")
                body += f'<p style="color:#d1c8bd;line-height:155%">{notes}</p>'
            sources = (
                f'<a style="color:#eab991" href="{english_url}">Wiki 英文原文 ↗</a>　'
                f'<a style="color:#cfa885" href="{page}?oldid={card.wiki_revision}{anchor}">中文节译来源</a>　'
                f'<a style="color:#cfa885" href="{page}?action=history">贡献者</a>　'
                '<a style="color:#cfa885" href="https://creativecommons.org/licenses/by-sa/4.0/">'
                'CC BY-SA 4.0</a>'
            )
            if self.sources.text() != sources:
                self.sources.setText(sources)
            self.show_image(card)
        if self.reader.property("content") != body:
            self.reader.setProperty("content", body)
            self.reader.setHtml(body)

    @staticmethod
    def image_group(card: Card) -> str:
        for group, (_, sections, _noun) in IMAGE_GROUPS.items():
            if card.section in sections:
                return group
        return ""

    @staticmethod
    def group_text(group: str) -> tuple[str, str]:
        label, _sections, noun = IMAGE_GROUPS.get(group, (group, (), "牌面"))
        return label, noun

    def group_cards(self, group: str) -> list[Card]:
        sections = IMAGE_GROUPS[group][1]
        return [card for card in self.cards if card.section in sections and card.wiki_image]

    def show_image(self, card: Card) -> None:
        if self.compact:
            return
        if self.images is None or not card.wiki_image:
            self.preview.hide()
            return
        self.preview.show()
        group = self.image_group(card)
        label, noun = self.group_text(group) if group else ("", "牌面")
        if group and self.images.is_batching(group):
            done, total = self.batch_state.get(group, (0, 0))
            self.preview.clear()
            self.preview.setText(f"正在缓存全部{label}{noun}…\n{done} / {total}")
            self.preview.setFixedHeight(180)
            self.preview.setCursor(Qt.CursorShape.ArrowCursor)
            self.preview.setToolTip(f"正在从 Wiki 逐张获取{noun}并缓存到本地")
            self.set_preview_cached(False)
            return
        if self.images.is_fetching(card):
            self.preview.clear()
            self.preview.setText(f"正在获取{noun}…")
            self.preview.setFixedHeight(180)
            self.preview.setCursor(Qt.CursorShape.ArrowCursor)
            self.preview.setToolTip(f"正在从 Wiki 获取{noun}")
            self.set_preview_cached(False)
            return
        pixmap = self.images.pixmap(card)
        if pixmap is not None:
            width = min(140, pixmap.width() * 2)
            scaled = pixmap.scaled(width, 260, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            self.preview.clear()
            self.preview.setPixmap(scaled)
            self.preview.setFixedHeight(max(180, scaled.height() + 20))
            if group:
                self.preview.setCursor(Qt.CursorShape.PointingHandCursor)
                self.preview.setToolTip(f"{noun}来自 Wiki，已缓存到本地\n点击可缓存全部{label}{noun}")
            else:
                self.preview.setCursor(Qt.CursorShape.ArrowCursor)
                self.preview.setToolTip(f"{noun}来自 Wiki，已缓存到本地")
            self.set_preview_cached(True)
            return
        error = self.images.errors.get(card.id)
        self.preview.clear()
        if group:
            self.preview.setText(f"获取失败\n点击重试全部{label}{noun}" if error
                                 else f"点击获取全部{label}{noun}")
            self.preview.setToolTip(error or f"从 Wiki 获取全部{label}{noun}并缓存到本地")
        else:
            self.preview.setText("获取失败\n点击重试" if error else "点击获取牌面")
            self.preview.setToolTip(error or "从 Wiki 获取牌面并缓存到本地")
        self.preview.setFixedHeight(180)
        self.preview.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_preview_cached(False)

    def set_preview_cached(self, cached: bool) -> None:
        if self.preview.property("cached") == cached:
            return
        self.preview.setProperty("cached", cached)
        self.preview.style().unpolish(self.preview)
        self.preview.style().polish(self.preview)

    def fetch_image(self) -> None:
        card = self.active_card
        if card is None or self.images is None or not card.wiki_image:
            return
        group = self.image_group(card)
        if group:
            if not self.images.is_batching(group):
                self.images.request_group(self.group_cards(group), group)
            self.show_image(card)
            return
        if self.images.is_fetching(card) or self.images.has(card):
            return
        self.images.forget_error(card)
        self.images.request(card)
        self.show_image(card)

    def batch_progress(self, group: str, done: int, total: int) -> None:
        self.batch_state[group] = (done, total)
        label, noun = self.group_text(group)
        self.show_status(f"正在缓存{label}{noun}… {done} / {total}")
        self.refresh_batch_preview(group)

    def batch_finished(self, group: str, cached: int, failed: int) -> None:
        self.batch_state.pop(group, None)
        label, noun = self.group_text(group)
        message = f"{label}{noun}缓存完成：{cached} 张"
        if failed:
            message += f"，{failed} 张失败"
        self.show_status(message)
        self.refresh_batch_preview(group)

    def refresh_batch_preview(self, group: str) -> None:
        if self.active_card and self.image_group(self.active_card) == group:
            self.show_image(self.active_card)

    def update_images(self, card_id: str) -> None:
        if self.active_card and (not card_id or self.active_card.id == card_id):
            self.show_image(self.active_card)

    def image_failed(self, card_id: str, message: str) -> None:
        if self.active_card and self.active_card.id == card_id:
            group = self.image_group(self.active_card)
            if group and self.images.is_batching(group):
                return
            noun = self.group_text(group)[1] if group else "牌面"
            self.show_image(self.active_card)
            self.show_status(f"{noun}获取失败：{message}")

    def toggle_favorite(self) -> None:
        if self.active_card is not None:
            self.status.hide()
            self.preferences.toggle_favorite(self.active_card.id)

    def show_status(self, message: str) -> None:
        self.status.setText(message)
        self.status.show()

    def restore_position(self) -> None:
        saved = self.preferences.geometry(self.settings_key)
        if saved and self.restoreGeometry(saved):
            return
        area = QApplication.primaryScreen().availableGeometry()
        if self.compact:
            self.move(area.right() - self.width() - 24, area.top() + 64)
        else:
            self.move(area.center() - self.rect().center())

    def remember_position(self) -> None:
        self.preferences.remember_window(self.settings_key, self.saveGeometry())

    def hideEvent(self, event):
        if self.compact and not event.spontaneous():
            self.remember_position()
            self.preferences.save()
        super().hideEvent(event)
