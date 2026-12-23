from html import escape
from urllib.parse import quote

from PySide6.QtCore import QCollator, QEvent, QLocale, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QListWidget,
    QMenu,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .catalog_view import EntryBanner, EntryDelegate
from .category_navigation import CategoryNavigation
from .dialogs import RavenDialog
from .theme import PALETTES, glyph, raven_mark, stylesheet, window_radius, wordmark
from .images import ImageCache
from .instance import MAIN_TITLE
from .library import Card, Preferences
from .library_reader import DamageChart, LibraryReader
from .map_page import MapPage
from .settings import SettingsPage
from .status_mark import StatusLine
from .titlebar import CornerGrip, HeaderBar
from .wiki import WikiCache
from .wiki_map import WikiMapCache

TRAIT_SECTIONS = ("猎人特质", "活动特质", "历史特质")
IMAGE_GROUPS = {
    "tarot": ("塔罗牌", ("塔罗牌",), "牌面"),
    "tools": ("工具", ("工具",), "图标"),
    "consumables": ("消耗品", ("消耗品",), "图标"),
    "traits": ("特质", TRAIT_SECTIONS, "图标"),
    "target": ("目标", ("首领", "野外目标", "怪物"), "图像"),
    "weapons": ("武器", ("武器",), "图像"),
}
WEAPON_STAT_LABELS = {
    "Damage": ("伤害", "Damage"),
    "Rate of fire": ("射速", "Rate of fire"),
    "Cycle time": ("循环", "Cycle time"),
    "Reload": ("装填", "Reload"),
    "Velocity": ("初速", "Velocity"),
    "Drop range": ("下坠", "Drop range"),
    "Recoil": ("后坐力", "Recoil"),
    "Spread": ("腰射扩散", "Spread"),
    "Sway": ("瞄准晃动", "Sway"),
    "Loaded": ("弹容", "Loaded"),
    "Reserve": ("备弹", "Reserve"),
    "Light melee": ("轻击伤害", "Light melee"),
    "Heavy melee": ("重击伤害", "Heavy melee"),
    "Light melee stamina": ("轻击体力", "Light melee stamina"),
    "Heavy melee stamina": ("重击体力", "Heavy melee stamina"),
}
WEAPON_AMMO_NAMES = {
    "Standard": "标准",
    "FMJ": "全金属被甲弹",
    "Subsonic": "亚音速弹",
    "Incendiary": "燃烧弹",
    "Poison": "毒弹",
    "Explosive": "爆炸弹",
    "High Velocity": "高速弹",
    "Spitzer": "尖头弹",
    "Dumdum": "达姆弹",
    "Flechette": "箭形弹",
    "Dragon Breath": "龙息弹",
    "Penny Shot": "硬币弹",
    "Slug": "独头弹",
    "Starshell": "星光弹",
    "Shredder": "硝基撕裂弹",
    "Explosive Bolt": "爆炸弩箭",
    "Shot Bolt": "霰弹弩箭",
    "Steel Bolt": "钢制弩箭",
    "Incendiary Bolt": "燃烧弩箭",
    "Dragon Breath Charge": "爆矛龙息装药",
    "Harpoon": "鱼叉",
    "Steel Ball": "钢珠弹",
    "Waxed Frag Charge": "防水破片装药",
    "Choke Compact Bolt": "短窒息弩箭",
    "Poison Compact Bolt": "短毒气弩箭",
}

STYLE = stylesheet("copper")


class WindowLayout(QVBoxLayout):
    def hasHeightForWidth(self) -> bool:
        # The window uses an explicit minimum. Tab contents wrap inside its available area.
        return False


class ImagePreview(QLabel):
    clicked = Signal()
    width_changed = Signal(int)
    PLACEHOLDER_HEIGHT = 180
    IMAGE_WIDTH = 140
    WIDE_IMAGE_WIDTH = 248
    PADDING = 16

    def __init__(self):
        super().__init__()
        self.setObjectName("artworkPreview")
        self.setAccessibleName("卡面预览")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.content_width = self.IMAGE_WIDTH
        self.setFixedWidth(self.content_width + self.PADDING)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.desired_height = self.PLACEHOLDER_HEIGHT
        self.setFixedHeight(self.PLACEHOLDER_HEIGHT)
        self.original = None
        self.wide_allowed = True
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_wide_allowed(self, allowed: bool) -> None:
        """Give landscape artwork a wider column only when the window has room."""
        if allowed == self.wide_allowed:
            return
        self.wide_allowed = allowed
        if self.original is not None:
            self.show_pixmap(self.original)

    def clear(self):
        self.original = None
        self.set_content_width(self.IMAGE_WIDTH)
        self.set_desired_height(self.PLACEHOLDER_HEIGHT)
        super().clear()

    @staticmethod
    def is_wide(pixmap) -> bool:
        return pixmap.width() >= pixmap.height() * 1.2

    def show_pixmap(self, pixmap):
        self.original = pixmap
        wide = self.wide_allowed and self.is_wide(pixmap)
        self.set_content_width(self.WIDE_IMAGE_WIDTH if wide else self.IMAGE_WIDTH)
        width = min(self.content_width, max(1, pixmap.width() * 2))
        height = round(width * pixmap.height() / max(1, pixmap.width()))
        self.set_desired_height(max(96, min(280, height + 18)))
        self.fit_image()

    def set_content_width(self, width):
        if width == self.content_width:
            return
        self.content_width = width
        total = width + self.PADDING
        self.setFixedWidth(total)
        self.width_changed.emit(total)

    def set_desired_height(self, height):
        self.desired_height = height
        self.fit_height(self.parentWidget().height() if self.parentWidget() else height)

    def fit_height(self, available):
        self.setFixedHeight(max(1, min(self.desired_height, available)))
        self.fit_image()

    def fit_image(self):
        if self.original is not None:
            self.setPixmap(self.original.scaled(
                min(self.content_width, self.original.width() * 2), max(1, self.height() - 18),
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
            ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_image()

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


class PreviewColumn(QWidget):
    """卡面所在的一列：贴顶显示，并在行高不足时压缩卡面，避免压到下方来源。"""

    def __init__(self, preview):
        super().__init__()
        self.preview = preview
        self.setFixedWidth(preview.width())
        preview.width_changed.connect(self.setFixedWidth)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(preview, 0, Qt.AlignmentFlag.AlignTop)
        layout.addStretch(1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.preview.fit_height(self.height())


class ReferenceWindow(QWidget):
    module_changed = Signal(bool)

    def __init__(self, cards: list[Card], preferences: Preferences,
                 cache: WikiCache | None = None, images: ImageCache | None = None,
                 maps: WikiMapCache | None = None, *, hunt_only: bool = False):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.theme = preferences.options["theme"]
        self.cards = cards
        self.cache = cache
        self.images = images
        self.maps = maps
        self.batch_state: dict[str, tuple[int, int]] = {}
        self.batch_errors: dict[str, str] = {}
        self.preferences = preferences
        self.setWindowTitle(MAIN_TITLE)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setMinimumSize(660, 480)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1120, area.width() - 40), min(740, area.height() - 40))

        frame = WindowLayout(self)
        frame.setContentsMargins(1, 1, 1, 1)
        frame.setSpacing(0)
        self.frame_layout = frame
        self.header = HeaderBar(self, "关闭", PALETTES[self.theme])
        frame.addWidget(self.header)
        content = QWidget()
        content.setObjectName("windowBody")
        frame.addWidget(content, 1)
        layout = QVBoxLayout(content)
        self.body_layout = layout
        margins = (20, 6, 20, 8)
        self.hunt_margins = margins
        layout.setContentsMargins(*margins)
        layout.setSpacing(8)

        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.tabs.currentChanged.connect(self.header.tabs.setCurrentIndex)
        self.header.tabs.currentChanged.connect(self.select_tab)
        brand = QWidget()
        brand.setObjectName("headerBrand")
        brand_row = QHBoxLayout(brand)
        brand_row.setContentsMargins(2, 3, 16, 3)
        brand_row.setSpacing(9)
        self.brand_mark = QLabel()
        self.brand_mark.setFixedSize(24, 24)
        self.brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.wordmark = QLabel()
        self.wordmark.setObjectName("brandLogo")
        self.wordmark.setPixmap(wordmark(PALETTES[self.theme].text, 17))
        brand_row.addWidget(self.brand_mark, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addWidget(self.wordmark, 0, Qt.AlignmentFlag.AlignVCenter)
        self.header.set_brand(brand)

        if not hunt_only:
            actions = QWidget()
            actions.setObjectName("headerActions")
            action_row = QHBoxLayout(actions)
            action_row.setContentsMargins(0, 3, 10, 3)
            game_switch = QWidget()
            game_switch.setObjectName("gameSwitch")
            game_switch.setAccessibleName("游戏板块")
            game_row = QHBoxLayout(game_switch)
            game_row.setContentsMargins(2, 2, 2, 2)
            game_row.setSpacing(0)
            self.games = QButtonGroup(game_switch)
            for index, name in enumerate(("猎杀对决", "逃离塔科夫")):
                button = QPushButton(name)
                button.setObjectName("gameSwitchButton")
                button.setAccessibleName(name)
                button.setCheckable(True)
                button.setFixedHeight(24)
                self.games.addButton(button, index)
                game_row.addWidget(button)
            self.games.button(0).setChecked(True)
            self.games.idClicked.connect(self.select_game)
            action_row.addWidget(game_switch)
            self.header.set_actions(actions)
        if cache:
            cache.changed.connect(self.update_cache)
        if images:
            images.changed.connect(self.update_images)
            images.failed.connect(self.image_failed)
            images.batch_progress.connect(self.batch_progress)
            images.batch_finished.connect(self.batch_finished)
        layout.addWidget(self.tabs, 1)
        self.hunt_selected = True
        self.tarkov_shell = None
        if not hunt_only:
            from .tarkov_shell import TarkovShell

            self.tarkov_shell = TarkovShell(
                marker_store=preferences.path.parent / "tarkov-markers.json",
                preferences=preferences,
            )
            layout.addWidget(self.tarkov_shell, 1)
            self.tarkov_shell.hide()
            self.header.maximized_changed.connect(self.tarkov_shell.grip.setHidden)
        self.header.maximized_changed.connect(self.apply_window_state)
        library = QWidget()
        library_layout = QVBoxLayout(library)
        library_layout.setContentsMargins(0, 12, 0, 0)
        self.tabs.addTab(library, "资料库")
        self.header.tabs.addTab("资料库")
        library_layout.setSpacing(10)

        self.search = QLineEdit()
        self.search.setAccessibleName("搜索资料")
        self.search.setClearButtonEnabled(True)
        self.search.installEventFilter(self)
        self.find = QShortcut(QKeySequence("Ctrl+K"), library)
        self.tabs.currentChanged.connect(lambda index: self.find.setEnabled(index == 0))
        self.find.activated.connect(self.focus_search)
        self.favorites_only = QPushButton("仅收藏")
        self.favorites_only.setCheckable(True)
        search_row = QHBoxLayout()
        self.search.setPlaceholderText("搜索中文名、英文名或别名")
        self.search_icon = self.search.addAction(glyph("search", PALETTES[self.theme].muted),
                                                 QLineEdit.ActionPosition.LeadingPosition)
        self.search_icon.triggered.connect(self.focus_search)
        self.favorites_only.setFixedWidth(104)
        for control in (self.search, self.favorites_only):
            control.setFixedHeight(36)
        search_row.setSpacing(8)
        self.index_toggle = QPushButton()
        self.index_toggle.setFixedSize(36, 36)
        self.index_toggle.setObjectName("indexToggle")
        self.index_toggle.setCheckable(True)
        search_row.addWidget(self.index_toggle)
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.favorites_only)
        library_layout.addLayout(search_row)

        self.entries = QListWidget()
        self.entries.setObjectName("results")
        self.entries.setAccessibleName("搜索结果")
        self.entries.setMouseTracking(True)
        self.entries.viewport().installEventFilter(self)
        self.star_pressed = None
        self.entries.setUniformItemSizes(True)
        self.entries.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.entries.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.entries.setTextElideMode(Qt.TextElideMode.ElideRight)
        body = QHBoxLayout()
        body.setSpacing(14)
        library_layout.addLayout(body, 1)
        listing = QWidget(library)
        listing.setObjectName("indexListing")
        index_layout = QVBoxLayout(listing)
        index_layout.setContentsMargins(0, 0, 0, 0)
        index_heading = QHBoxLayout()
        index_heading.setContentsMargins(10, 2, 10, 8)
        self.result_count = QLabel()
        self.result_count.setObjectName("indexCount")
        index_heading.addWidget(self.result_count)
        index_heading.addStretch()
        self.sort_button = QToolButton()
        self.sort_button.setObjectName("indexSort")
        self.sort_button.setAccessibleName("资料排序")
        self.sort_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        sort_menu = QMenu(self.sort_button)
        self.sort_button.setMenu(sort_menu)
        self.sort_choices = {}
        self.sort_key = "default"
        self.collator = QCollator(QLocale("zh_CN"))
        self.collator.setNumericMode(True)
        for key, title in (("default", "默认顺序"), ("name", "中文名称"), ("english_name", "英文名称"),
                           ("price", "价格 ↑"), ("Damage", "伤害 ↓"), ("Velocity", "初速 ↓")):
            action = sort_menu.addAction(title)
            action.setCheckable(True)
            action.triggered.connect(lambda checked, k=key: self.sort_entries(k))
            self.sort_choices[key] = action
        index_heading.addWidget(self.sort_button)
        index_layout.addLayout(index_heading)
        index_layout.addWidget(self.entries, 1)
        self.entries.setItemDelegate(EntryDelegate(self))
        self.section = CategoryNavigation(cards, listing, self.entries)
        self.index_panel = self.section
        body.addWidget(self.index_panel)
        self.index_toggle.toggled.connect(self.collapse_index)
        self.search.textChanged.connect(self.show_index)
        self.favorites_only.toggled.connect(self.show_index)
        self.card = QFrame()
        self.card.setObjectName("card")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(1, 1, 1, 1)
        card_layout.setSpacing(0)
        self.favorite_button = QPushButton()
        self.favorite_button.setObjectName("saveEntry")
        self.favorite_button.setCheckable(True)
        self.banner = EntryBanner()
        card_layout.addWidget(self.banner)
        self.article = QVBoxLayout()
        card_layout.addLayout(self.article, 1)
        self.favorite_button.setFixedSize(30, 30)
        self.favorite_button.setIconSize(QSize(18, 18))
        language_row = QHBoxLayout()
        language_row.setSpacing(4)
        self.artwork = QLabel()
        self.artwork.setTextFormat(Qt.TextFormat.RichText)
        self.artwork.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                             Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.artwork.setOpenExternalLinks(True)
        self.artwork.setToolTip("查看 Wiki 图片来源")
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
        language_row.addStretch()
        self.jump_buttons = []
        self.jump_menu = QToolButton()
        self.jump_menu.setObjectName("indexSort")
        self.jump_menu.setAccessibleName("跳转到武器章节")
        self.jump_menu.setText("章节")
        self.jump_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.jump_menu)
        self.jump_menu.setMenu(menu)
        for title, anchor in (("概览", "overview"), ("详细参数", "stats"), ("伤害衰减", "falloff")):
            button = QPushButton(title)
            button.setObjectName("jumpButton")
            action = menu.addAction(title)
            button.clicked.connect(lambda checked=False, target=anchor: self.jump_to(target))
            action.triggered.connect(button.click)
            language_row.addWidget(button)
            self.jump_buttons.append((button, action))
        language_row.addWidget(self.jump_menu)
        language_row.addStretch()
        self.weapon_download = QPushButton()
        self.weapon_download.setObjectName("weaponDownload")
        self.weapon_download.setCursor(Qt.CursorShape.PointingHandCursor)
        self.weapon_download.clicked.connect(lambda: self.fetch_group("weapons"))
        self.weapon_download.hide()
        self.weapon_result = None
        language_row.addWidget(self.weapon_download)
        self.cache_art = QToolButton()
        self.cache_art.setObjectName("quietButton")
        self.cache_art.setFixedSize(28, 28)
        self.cache_art.clicked.connect(self.fetch_image)
        self.cache_art.hide()
        language_row.addWidget(self.cache_art)
        self.banner.item.clicked.connect(self.enlarge_item)
        language_row.addWidget(self.artwork)
        language_row.addSpacing(6)
        language_row.addWidget(self.favorite_button)
        self.article.addLayout(language_row)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        self.article.addWidget(rule)
        self.reader = LibraryReader()
        self.reader.setOpenExternalLinks(True)
        self.reader.setMinimumSize(0, 0)
        self.reader.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.reader.setObjectName("reader")
        detail_row = QHBoxLayout()
        detail_row.setSpacing(12)
        self.preview = ImagePreview()
        self.preview.clicked.connect(self.fetch_image)
        self.preview.hide()
        self.preview_column = PreviewColumn(self.preview)
        self.preview_column.hide()
        detail_row.addWidget(self.preview_column)
        detail_row.addWidget(self.reader, 1)
        self.article.addLayout(detail_row, 1)
        self.sources = QLabel()
        self.sources.setObjectName("entrySources")
        self.sources.setTextFormat(Qt.TextFormat.RichText)
        self.sources.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                             Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.sources.setOpenExternalLinks(True)
        self.sources.setWordWrap(True)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        self.article.addWidget(rule)
        source_row = QHBoxLayout()
        self.source_toggle = QPushButton("来源与许可")
        self.source_toggle.setObjectName("sourceToggle")
        self.source_toggle.setCheckable(True)
        self.source_toggle.toggled.connect(self.sources.setVisible)
        self.source_toggle.toggled.connect(self.sync_source_icon)
        self.sources.hide()
        self.original_link = QLabel()
        self.original_link.setObjectName("entrySources")
        self.original_link.setOpenExternalLinks(True)
        self.original_link.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        source_row.addWidget(self.source_toggle)
        source_row.addStretch()
        source_row.addWidget(self.original_link)
        self.source_toggle.toggled.connect(self.original_link.setHidden)
        self.article.addLayout(source_row)
        self.article.addWidget(self.sources)
        body.addWidget(self.card, 1)
        self.empty_title = QLabel("没有匹配的资料")
        self.empty_title.setObjectName("emptyTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty = QLabel()
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("emptyHint")
        self.no_results = QWidget()
        empty_layout = QVBoxLayout(self.no_results)
        empty_layout.setSpacing(6)
        empty_layout.addStretch()
        empty_layout.addWidget(self.empty_title)
        empty_layout.addWidget(self.empty)
        self.reset_filters = QPushButton("清空筛选")
        self.reset_filters.setFixedHeight(32)
        self.reset_filters.clicked.connect(self.clear_filters)
        empty_layout.addSpacing(6)
        empty_layout.addWidget(self.reset_filters, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        body.addWidget(self.no_results, 1)

        self.map_page = MapPage(preferences, maps=maps)
        self.tabs.addTab(self.map_page, "地图")
        self.header.tabs.addTab("地图")
        self.settings = SettingsPage(preferences, cache, cards, images=images, maps=maps, hunt_only=hunt_only)
        self.tabs.addTab(self.settings, "设置")
        self.header.tabs.addTab("设置")
        preferences.option_changed.connect(self.apply_option)

        self.status = StatusLine()
        self.footer_bar = QWidget()
        footer = QHBoxLayout(self.footer_bar)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(10)
        self.footer_bar.setMinimumHeight(22)
        footer.addStretch(1)
        self.library_hint = QLabel("Ctrl K  搜索    ↑ ↓  切换条目")
        self.library_hint.setObjectName("shortcut")
        self.tabs.currentChanged.connect(
            lambda index: self.library_hint.setVisible(self.hunt_selected and index == 0)
        )
        footer.addWidget(self.library_hint)
        size_grip = CornerGrip(self)
        self.header.maximized_changed.connect(size_grip.setHidden)
        footer.addWidget(size_grip, 0, Qt.AlignmentFlag.AlignBottom)
        # Share the existing footer baseline, so a batch never resizes the reader.
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        bottom.addWidget(self.status, 1, Qt.AlignmentFlag.AlignVCenter)
        bottom.addWidget(self.footer_bar)
        layout.addLayout(bottom)

        self.compact_stats = False
        self.active_card: Card | None = None
        self.entries.currentRowChanged.connect(self.display)
        self.section.changed.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.favorites_only.toggled.connect(self.refresh)
        self.favorite_button.clicked.connect(self.toggle_favorite)
        self.preferences.favorites_changed.connect(self.refresh)
        self.preferences.translation_changed.connect(self.update_translation)
        self.preferences.save_failed.connect(self.status.show_failed)
        self.apply_appearance()
        self.refresh()
        if cache:
            self.update_cache()
        self.restore_position()

    def select_game(self, index: int) -> None:
        if self.tarkov_shell is None or self.hunt_selected == (index == 0):
            return
        self.hunt_selected = index == 0
        self.tabs.setVisible(self.hunt_selected)
        self.header.tabs.setVisible(self.hunt_selected)
        self.tarkov_shell.setVisible(not self.hunt_selected)
        self.footer_bar.setVisible(self.hunt_selected)
        if self.hunt_selected:
            self.body_layout.setContentsMargins(*self.hunt_margins)
            self.body_layout.setSpacing(8)
        else:
            self.body_layout.setContentsMargins(0, 0, 0, 0)
            self.body_layout.setSpacing(0)
        self.library_hint.setVisible(self.hunt_selected and self.tabs.currentIndex() == 0)
        self.find.setEnabled(self.hunt_selected and self.tabs.currentIndex() == 0)
        self.module_changed.emit(self.hunt_selected)

    def corner_radius(self) -> int:
        if self.isMaximized() or self.isFullScreen():
            return 0
        return window_radius(PALETTES[self.theme])

    def apply_window_state(self, maximized: bool) -> None:
        margin = 0 if maximized else 1
        self.frame_layout.setContentsMargins(margin, margin, margin, margin)
        self.header.set_maximized_state(maximized)
        shell = self.tarkov_shell
        if shell is not None:
            nav = getattr(shell, "nav", None)
            if nav is not None:
                nav.setProperty("maximizedWindow", "true" if maximized else "false")
                nav.style().unpolish(nav)
                nav.style().polish(nav)
        self.update()

    def paintEvent(self, event):
        colors = PALETTES[self.theme]
        radius = self.corner_radius()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not radius:
            painter.fillRect(self.rect(), QColor(colors.bg))
            return
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(colors.bg))
        painter.setPen(QPen(QColor(colors.line_strong), 1))
        painter.drawRoundedRect(rect, radius, radius)

    def select_tab(self, index: int) -> None:
        if index >= 0 and index != self.tabs.currentIndex():
            self.tabs.setCurrentIndex(index)

    def apply_option(self, key):
        if key == "theme":
            self.theme = self.preferences.options[key]
            self.apply_appearance()
            if self.active_card:
                self.display(self.entries.currentRow())

    def apply_appearance(self):
        palette = PALETTES[self.theme]
        self.update()
        self.header.tabs.set_colors(palette)
        self.header.tabs.sync_indicator()
        self.section.set_theme(palette)
        self.status.set_colors(palette.accent, palette.success, palette.danger, palette.text)
        self.brand_mark.setPixmap(raven_mark(22))
        self.wordmark.setPixmap(wordmark(palette.text, 17))
        self.index_toggle.setIcon(glyph("sidebar", palette.text))
        self.sync_index_label()
        self.sync_source_icon()
        self.search_icon.setIcon(glyph("search", palette.muted))
        self.favorites_only.setIcon(glyph("star", palette.accent))
        if self.tarkov_shell is not None:
            self.tarkov_shell.sync_icons(palette)
        self.entries.doItemsLayout()
        if self.entries.currentItem():
            self.entries.scrollToItem(self.entries.currentItem())
        self.adjust_article()

    def adjust_article(self):
        dense = self.theme == "signal"
        tight = self.height() < 580
        narrow = self.width() < 860
        if hasattr(self, "preview"):
            self.preview.set_wide_allowed(not narrow)
            if not self.weapon_download.isHidden():
                self.update_weapon_download()
            self.size_cache_button()
        self.index_panel.setFixedWidth(max(196, min(276, self.width() // 4)))
        self.article.setSpacing(3 if tight else 7)
        margin = 12 if tight else (16 if narrow else 24)
        self.article.setContentsMargins(margin, 6 if tight else 12, margin, 8 if tight else 14)
        height = 70 if tight else (84 if narrow or dense else 98)
        self.update_jumps()
        if self.banner.item.pixmap is not None:
            height = 96 if tight else (122 if narrow or dense else 148)
            if self.banner.item.kind == "scene":
                height = 108 if tight else (136 if narrow else 166)
            elif self.banner.item.kind == "badge":
                height = 96 if tight else (118 if narrow or dense else 132)
        self.banner.setFixedHeight(height)
        self.sync_stat_width()

    def sync_stat_width(self):
        compact = self.width() < 850 and not self.index_toggle.isChecked()
        height = DamageChart.SMALL_HEIGHT if self.height() < 580 else DamageChart.HEIGHT
        if self.compact_stats != compact or self.reader.chart_height != height:
            self.reader.chart_height = height
            self.compact_stats = compact
            if self.active_card:
                self.render(self.active_card)

    def resizeEvent(self, event):
        if hasattr(self, "article"):
            self.adjust_article()
        super().resizeEvent(event)

    def sync_index_label(self):
        label = "展开资料索引" if self.index_toggle.isChecked() else "收起资料索引"
        self.index_toggle.setToolTip(label)
        self.index_toggle.setAccessibleName(label)

    def collapse_index(self, collapsed):
        self.index_panel.setVisible(not collapsed)
        self.sync_index_label()
        self.update_jumps()
        self.sync_stat_width()

    def sync_source_icon(self):
        arrow = "chevron-down" if self.source_toggle.isChecked() else "chevron"
        self.source_toggle.setIcon(glyph(arrow, PALETTES[self.theme].muted))

    def update_jumps(self):
        card = self.active_card
        weapon = bool(card and card.weapon_stats)
        compact = self.width() < (730 if self.index_toggle.isChecked() else 1020)
        self.jump_menu.setVisible(weapon and compact)
        for i, (button, action) in enumerate(self.jump_buttons):
            available = weapon and (i < 2 or bool(card.weapon_stats.get("damage_by_distance")))
            button.setVisible(available and not compact)
            action.setVisible(available)

    def jump_to(self, anchor):
        if anchor == "overview":
            self.reader.verticalScrollBar().setValue(0)
        else:
            self.reader.scrollToAnchor(anchor)

    def sort_entries(self, key):
        self.sort_key = key
        self.refresh()

    def order_matches(self):
        weapons = bool(self.matches) and all(c.weapon_type_en for c in self.matches)
        self.sort_choices["price"].setVisible(weapons and any(c.price is not None for c in self.matches))
        stats = weapons and all(c.weapon_stats for c in self.matches)
        for key in ("Damage", "Velocity"):
            self.sort_choices[key].setVisible(stats)
        if self.matches and not self.sort_choices[self.sort_key].isVisible():
            self.sort_key = "default"
        for key, action in self.sort_choices.items():
            action.setChecked(key == self.sort_key)
        self.sort_button.setText(self.sort_choices[self.sort_key].text() + "  ▾")
        if self.sort_key == "name":
            self.matches.sort(key=lambda c: self.collator.sortKey(c.name))
        elif self.sort_key == "english_name":
            self.matches.sort(key=lambda c: c.english_name.casefold())
        elif self.sort_key == "price":
            self.matches.sort(key=lambda c: c.price if c.price is not None else float("inf"))
        elif self.sort_key != "default":
            def numeric_stat(card):
                raw = self.weapon_stat_rows(card).get(self.sort_key, "")
                try:
                    return float(raw.partition(" ")[0])
                except ValueError:
                    return float("-inf")
            self.matches.sort(key=numeric_stat, reverse=True)

    def focus_search(self):
        self.show_index()
        self.search.setFocus()
        self.search.selectAll()

    def show_index(self):
        self.index_toggle.setChecked(False)
        if self.section.opened:
            self.section.switch(focus=False)

    def clear_filters(self):
        self.search.clear()
        self.section.clear()
        self.favorites_only.setChecked(False)
        self.focus_search()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) and watched is self.entries.viewport():
            if event.button() == Qt.LeftButton:
                index = self.entries.indexAt(event.position().toPoint())
                star = index.isValid() and event.position().x() >= self.entries.visualRect(index).right() - 28
                if event.type() == QEvent.MouseButtonPress:
                    self.star_pressed = self.matches[index.row()].id if star else None
                    if star:
                        return True
                elif self.star_pressed:
                    pressed, self.star_pressed = self.star_pressed, None
                    if star and self.matches[index.row()].id == pressed:
                        self.preferences.toggle_favorite(pressed)
                    return True
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.navigate(1 if event.key() == Qt.Key.Key_Down else -1)
                return True
            if event.key() == Qt.Key.Key_Escape and self.search.text():
                self.search.clear()
                return True
        return super().eventFilter(watched, event)

    def refresh(self) -> None:
        query = self.search.text()
        favorites_only = self.favorites_only.isChecked()
        sections = self.section.selected_sections
        self.matches = [
            c for c in self.cards if c.matches(query)
            and (sections is None or any(section in c.filter_sections for section in sections))
            and (not favorites_only or c.id in self.preferences.favorites)
        ]
        self.order_matches()
        row = self.matches.index(self.active_card) if self.active_card in self.matches else 0
        self.entries.blockSignals(True)
        self.entries.clear()
        self.entries.addItems([c.name + ("   ★" if c.id in self.preferences.favorites else "")
                               for c in self.matches])
        for i, card in enumerate(self.matches):
            self.entries.item(i).setToolTip(f"{card.name} · {card.english_name} · {card.section}")
        self.entries.setCurrentRow(row)
        self.entries.blockSignals(False)
        self.result_count.setText(f"{len(self.matches)} 条")
        self.display(self.entries.currentRow())

    def navigate(self, step):
        if self.matches:
            self.entries.setCurrentRow((self.entries.currentRow() + step) % len(self.matches))

    def update_cache(self):
        if self.active_card:
            self.render(self.active_card)

    def display(self, row):
        self.active_card = self.matches[row] if row >= 0 else None
        card = self.active_card
        self.card.setVisible(card is not None)
        self.no_results.setVisible(card is None)
        if card is None:
            filtered = self.favorites_only.isChecked()
            self.empty_title.setText("没有符合筛选的收藏" if filtered else "没有匹配的资料")
            self.empty.setText("取消「仅收藏」或换个关键词试试。" if filtered
                               else "试试其他中文名、英文名或别名，也可以清空分类筛选。")
            return
        self.banner.set_card(card)
        self.render(card)
        saved = card.id in self.preferences.favorites
        self.favorite_button.setIcon(glyph("star", PALETTES[self.theme].accent, saved))
        self.favorite_button.setChecked(saved)
        action = "取消收藏" if saved else "收藏"
        self.favorite_button.setAccessibleName(action)
        self.favorite_button.setToolTip(action)
        self.favorite_button.setAccessibleDescription(card.name)

    def update_translation(self, card_id):
        if self.active_card and self.active_card.id == card_id:
            self.render(self.active_card)

    def article_section(self, heading, text):
        colors = PALETTES[self.theme]
        title = f'<p style="color:{colors.accent};font-size:14px;margin:10px 0 4px"><b>{heading}</b></p>'
        return title + (f'<p style="line-height:150%;margin:0 0 8px">{text}</p>' if text else "")

    @staticmethod
    def weapon_stat_rows(card: Card) -> dict[str, str]:
        stats = card.weapon_stats or {}
        columns = stats.get("columns") or []
        index = columns.index("Standard") if "Standard" in columns else 0
        rows = {}
        for group in stats.get("groups") or []:
            for row in group.get("rows") or []:
                values = row.get("values") or []
                label = str(row.get("label") or "")
                if not label:
                    continue
                if index < len(values):
                    rows[label] = str(values[index])
                elif values:
                    rows[label] = str(values[0])
        return rows

    @staticmethod
    def weapon_unit_value(label: str, raw: str, english: bool) -> str:
        if english or not raw:
            return raw
        if label == "Rate of fire":
            return raw.replace(" rpm", " 发/分")
        if label in ("Cycle time", "Reload"):
            return raw.replace(" s", " 秒")
        if label == "Velocity":
            return raw.replace(" m/s", " 米/秒")
        if label == "Drop range":
            return raw.replace(" m", " 米")
        return raw

    @classmethod
    def weapon_stat_lines(cls, card: Card, english: bool = False) -> list[str]:
        lines = []
        parts = []
        if card.ammo_type and card.ammo_type_en != "Melee":
            ammo = card.ammo_type_en if english and card.ammo_type_en else card.ammo_type
            parts.append(f"{'Ammo' if english else '弹药'}　{ammo}")
        if card.slot_size:
            parts.append(f"{'Slots' if english else '栏位'}　{card.slot_size}"
                         + ("" if english else " 格"))
        price = f"${card.price:,}" if card.price is not None else ("Not sold" if english else "不在售")
        parts.append(f"{'Price' if english else '价格'}　{price}")
        lines.append("　　".join(parts))

        rows = cls.weapon_stat_rows(card)
        for labels in (("Damage", "Rate of fire", "Cycle time"),
                       ("Reload", "Velocity", "Drop range"),
                       ("Recoil", "Spread", "Sway"),
                       ("Loaded", "Reserve")):
            values = []
            for label in labels:
                raw = rows.get(label, "")
                if not raw:
                    continue
                zh, en = WEAPON_STAT_LABELS[label]
                values.append(f"{en if english else zh}　{cls.weapon_unit_value(label, raw, english)}")
            if values:
                lines.append("　　".join(values))

        light, heavy = rows.get("Light melee", ""), rows.get("Heavy melee", "")
        if light or heavy:
            melee = []
            if light:
                melee.append(f"{'Light' if english else '轻击'} {light}")
            if heavy:
                melee.append(f"{'Heavy' if english else '重击'} {heavy}")
            text = f"{'Melee' if english else '近战'}　" + " · ".join(melee)
            stamina = []
            if rows.get("Light melee stamina"):
                stamina.append(f"{'Light' if english else '轻击'}体力 {rows['Light melee stamina']}"
                               if not english else f"Light stamina {rows['Light melee stamina']}")
            if rows.get("Heavy melee stamina"):
                stamina.append(f"{'Heavy' if english else '重击'}体力 {rows['Heavy melee stamina']}"
                               if not english else f"Heavy stamina {rows['Heavy melee stamina']}")
            if stamina:
                text += " (" + " · ".join(stamina) + ")" if english else "（" + " · ".join(stamina) + "）"
            lines.append(text)

        falloff = (card.weapon_stats or {}).get("damage_by_distance") or {}
        distances = [str(value) for value in falloff.get("distances") or []]
        fall_rows = falloff.get("rows") or []
        if distances and fall_rows:
            distance_text = " / ".join(distances)
            lines.append(
                f"Damage falloff (chest, {distance_text} m)" if english
                else f"伤害衰减（躯干，{distance_text} 米）"
            )
            for row in fall_rows:
                ammo = str(row.get("ammo") or "")
                if not english:
                    ammo = WEAPON_AMMO_NAMES.get(ammo, ammo)
                values = " / ".join(str(value) for value in row.get("values") or [])
                lines.append(f"{ammo}: {values}" if english else f"{ammo}：{values}")
        return lines

    @staticmethod
    def stat_lines(card: Card, english: bool = False) -> list[str]:
        lines = []
        if card.ammo_type:
            lines.extend(ReferenceWindow.weapon_stat_lines(card, english))
        return ReferenceWindow._append_card_stats(card, english, lines)

    @staticmethod
    def target_totals(card: Card, english: bool) -> list[tuple[str, str]]:
        pairs = []
        if card.health:
            pairs.append(('HP' if english else '生命值', f'{card.health:,}'))
        if card.xp and card.banish_xp:
            kill, banish = ("Kill", "Banish") if english else ("击败", "驱逐")
            pairs.append(('XP' if english else '经验', f"{kill} {card.xp:,} · {banish} {card.banish_xp:,}"))
        elif card.banish_xp:
            pairs.append(('XP' if english else '经验', f"{'Banish' if english else '驱逐'} {card.banish_xp:,}"))
        elif card.xp:
            pairs.append(('XP' if english else '经验', f"{card.xp:,}"))
        return pairs

    @staticmethod
    def damage_multipliers(card: Card, english: bool) -> list[tuple[str, str]]:
        pairs = []
        if card.multipliers:
            for key, label_en, label_zh in (("head", "Head", "头部"), ("chest", "Chest", "胸部"),
                                            ("arms", "Arms", "手臂"), ("legs", "Legs", "腿部")):
                if key not in card.multipliers:
                    continue
                value = card.multipliers[key]
                shown = "—" if value is None else f"×{value:g}"
                pairs.append((label_en if english else label_zh, shown))
        return pairs

    @classmethod
    def target_pairs(cls, card: Card, english: bool) -> list[tuple[str, str]]:
        return cls.target_totals(card, english) + cls.damage_multipliers(card, english)

    @staticmethod
    def _append_card_stats(card: Card, english: bool, lines: list[str]) -> list[str]:
        for label, value in ReferenceWindow.target_pairs(card, english):
            space = "　" if label in ("HP", "XP", "生命值", "经验") else " "
            lines.append(label + space + value)
        return lines

    def stats_table(self, items: list[tuple[str, str]]) -> str:
        colors = PALETTES[self.theme]
        parts = []
        for index in range(0, len(items), 2):
            bg = colors.panel if (index // 2) % 2 == 0 else colors.field
            cells = []
            for label, value in items[index:index + 2]:
                cells.append(
                    f'<td width="20%" style="color:{colors.muted};font-size:12px">{escape(label)}</td>'
                    f'<td width="30%" style="color:{colors.text};font-size:13px">{escape(value)}</td>'
                )
            if len(items[index:index + 2]) == 1:
                cells.append('<td width="20%"></td><td width="30%"></td>')
            parts.append(f'<tr bgcolor="{bg}">' + "".join(cells) + "</tr>")
        # Leave room for QTextDocument's fractional column rounding.
        return '<table cellspacing="0" cellpadding="5" width="99%">' + "".join(parts) + "</table>"

    def highlights(self, pairs):
        colors = PALETTES[self.theme]
        columns = 2 if self.compact_stats else len(pairs)
        if not pairs:
            return ""
        width = 100 // columns
        parts = ['<table width="99%" cellpadding="7" cellspacing="1">']
        for start in range(0, len(pairs), columns):
            parts.append("<tr>")
            for label, value in pairs[start:start + columns]:
                number, _, unit = value.partition(" ")
                if not number[:1].isdigit():
                    number, unit = value, ""
                parts.append(
                    f'<td bgcolor="{colors.panel}" width="{width}%">'
                    f'<span style="color:{colors.muted};font-size:12px">{escape(label)}</span><br>'
                    f'<b style="color:{colors.accent};font-size:19px">{escape(number)}</b>'
                    f'<span style="color:{colors.muted};font-size:12px"> {escape(unit)}</span></td>'
                )
            parts.append("</tr>")
        return "".join(parts) + "</table>"

    def core_stats(self, card, english):
        if card.weapon_stats:
            rows = self.weapon_stat_rows(card)
            keys = ("Damage", "Rate of fire", "Velocity") if "Damage" in rows else (
                "Light melee", "Heavy melee", "Heavy melee stamina")
            pairs = [(WEAPON_STAT_LABELS[key][int(english)], self.weapon_unit_value(key, rows[key], english))
                     for key in keys if rows.get(key)]
            if card.price is not None:
                pairs.append(("Price" if english else "价格", f"${card.price:,}"))
        else:
            pairs = self.target_totals(card, english)
        return self.highlights(pairs)

    def weapon_stats_html(self, card: Card, english: bool = False) -> str:
        colors = PALETTES[self.theme]
        rows = self.weapon_stat_rows(card)
        pairs = []
        if card.ammo_type and card.ammo_type_en != "Melee":
            ammo = card.ammo_type_en if english and card.ammo_type_en else card.ammo_type
            pairs.append(("Ammo" if english else "弹药", ammo))
        if card.slot_size:
            pairs.append(("Slots" if english else "栏位",
                          str(card.slot_size) if english else f"{card.slot_size} 格"))
        price = f"${card.price:,}" if card.price is not None else ("Not sold" if english else "不在售")
        pairs.append(("Price" if english else "价格", price))

        def heading(text, anchor):
            return (f'<p style="color:{colors.accent};font-size:14px;margin:12px 0 5px">'
                    f'<a name="{anchor}"></a><b>{escape(text)}</b></p>')

        sections = [heading("Weapon stats" if english else "基础参数", "stats")]
        groups = [
            ("射击性能", "Ballistics", ("Damage", "Rate of fire", "Velocity", "Drop range")),
            ("装填与供弹", "Loading", ("Loaded", "Reserve", "Cycle time", "Reload")),
            ("操控性能", "Handling", ("Recoil", "Spread", "Sway")),
            ("近战性能", "Melee", ("Light melee", "Heavy melee", "Light melee stamina", "Heavy melee stamina")),
        ]
        for zh, en, labels in groups:
            values = [(WEAPON_STAT_LABELS[key][int(english)], self.weapon_unit_value(key, rows[key], english))
                      for key in labels if rows.get(key)]
            if not values:
                continue
            if "Damage" in rows:
                sections.append(self.stats_table(pairs))
                sections.append(heading(en if english else zh, labels[0].replace(" ", "-")))
                pairs = []
            pairs.extend(values)
        sections.append(self.stats_table(pairs))

        falloff = (card.weapon_stats or {}).get("damage_by_distance") or {}
        distances = [str(value) for value in falloff.get("distances") or []]
        fall_rows = falloff.get("rows") or []
        if distances and fall_rows:
            sections.append(heading(
                "Damage falloff (chest, distance in m)" if english
                else "伤害衰减（躯干，距离：米）", "falloff"
            ))
            sections.append(self.reader.chart_placeholder)
            header_cells = (f'<td style="color:{colors.muted};font-size:12px">'
                            f'<b>{"Ammo" if english else "弹药"}</b></td>')
            header_cells += "".join(
                f'<td align="right" style="color:{colors.muted};font-size:12px"><b>{escape(d)}</b></td>'
                for d in distances
            )
            fall_parts = [f'<tr bgcolor="{colors.panel_alt}">{header_cells}</tr>']
            for index, row in enumerate(fall_rows):
                bg = colors.panel if index % 2 == 0 else colors.field
                ammo = str(row.get("ammo") or "")
                if not english:
                    ammo = WEAPON_AMMO_NAMES.get(ammo, ammo)
                cells = (f'<td style="color:{colors.text};font-size:12px">{escape(ammo)}</td>')
                cells += "".join(
                    f'<td align="right" style="color:{colors.text};font-size:12px">{escape(str(v))}</td>'
                    for v in row.get("values") or []
                )
                fall_parts.append(f'<tr bgcolor="{bg}">{cells}</tr>')
            sections.extend(['<table cellspacing="0" cellpadding="4" width="99%">',
                             "".join(fall_parts), "</table>"])
        return "".join(sections)

    def ammo_weapons(self, card, english):
        # Only list explicit matches from the offline weapon cards. Generic
        # "Special ammo" does not identify a specific bolt or cartridge.
        ammo = card.english_name
        column = ammo.removesuffix(" Ammo")
        if column.endswith(" Arrows"):
            column = column[:-1]
        matches = []
        for weapon in self.cards:
            if not weapon.ammo_type_en:
                continue
            standard = weapon.ammo_type_en.casefold() == ammo.casefold()
            if ammo == "Shells":
                standard = weapon.ammo_type_en == "Shotgun ammo"
            if standard or column in weapon.weapon_stats.get("columns", []):
                matches.append(escape(weapon.english_name if english else weapon.name))
        if not matches:
            return ""
        title = "Weapons in library" if english else "资料库中的适用武器"
        return self.article_section(f"{title} · {len(matches)}", "　·　".join(matches))

    def render(self, card):
        card = self.preferences.translated_card(card)
        colors = PALETTES[self.theme]
        english = self.english.isChecked()
        summary = escape(card.summary).replace("\n", "<br>")
        weapon_card = bool(card.weapon_stats)
        changed_card = self.reader.property("cardId") != card.id
        self.reader.setProperty("cardId", card.id)
        self.update_jumps()
        body = self.core_stats(card, english)
        page = "https://huntshowdown.wiki.gg/wiki/" + quote(card.wiki_page)
        self.artwork.setVisible(bool(card.wiki_image))
        self.show_image(card)
        if card.wiki_image:
            source = self.images.legacy_sources.get(card.id, card.wiki_image) if self.images else card.wiki_image
            image_path = quote(source.replace(" ", "_"), safe=":")
            group = self.image_group(card)
            noun = "图像" if card.section == "弹药" else self.group_text(group)[1]
            self.artwork.setText(f'<a style="color:{colors.accent}" '
                                 f'href="https://huntshowdown.wiki.gg/wiki/{image_path}">Wiki {noun} ↗</a>')
            self.artwork.setToolTip("查看 Wiki 图片来源")
        anchor = f"#{quote(card.wiki_anchor)}" if card.wiki_anchor else ""
        item = self.cache.cached_item(card) if self.cache else None
        english_url = page + anchor
        if english:
            if item:
                english_url = f'{page}?oldid={item["revision"]}{anchor}'
                body += self.article_section("Overview", escape(item["text"]).replace("\n", "<br>"))
            else:
                body += (f'<p style="color:{colors.muted}">这条资料还没有英文缓存。'
                         '可在「设置 → 离线资料」更新所属板块，或打开下方的 Wiki 原文。</p>')
        else:
            headings = {"首领": "关键机制", "野外目标": "遭遇要点", "怪物": "应对要点",
                        "塔罗牌": "牌面效果", "工具": "工具用途", "消耗品": "使用效果",
                        "弹药": "弹药特性", "基础机制": "机制概览"}
            title = "武器简介" if weapon_card else headings.get(card.section, "要点")
            if card.section in TRAIT_SECTIONS:
                title = "特质效果"
            if card.section in TRAIT_SECTIONS or card.section in ("塔罗牌", "工具", "消耗品", "弹药"):
                body += (f'<table width="99%" cellpadding="10" cellspacing="0"><tr bgcolor="{colors.panel}">'
                         f'<td><b style="color:{colors.accent};font-size:13px">{title}</b>'
                         f'<p style="line-height:145%;margin:6px 0 0">{summary}</p></td></tr></table>')
            else:
                body += self.article_section(title, summary)

        if weapon_card:
            body += self.weapon_stats_html(card, english)
        else:
            stats = self.damage_multipliers(card, english)
            if stats:
                body += self.article_section("Base stats · Damage multipliers" if english else "基础数据 · 伤害倍率", "")
                body += self.stats_table(stats)
        if not english and card.notes:
            title = {"弹药": "使用与兼容性", "塔罗牌": "牌面说明", "基础机制": "规则详解",
                     "工具": "使用说明", "消耗品": "使用说明"}.get(card.section, "补充说明")
            body += self.article_section(title, escape(card.notes).replace("\n", "<br>"))
        if card.section == "弹药":
            body += self.ammo_weapons(card, english)
        self.original_link.setText(
            f'<a style="color:{colors.accent}" href="{english_url}">Wiki 原文 ↗</a>')
        sources = (
            f'<a style="color:{colors.accent}" href="{english_url}">Wiki 英文原文 ↗</a>　'
            f'<a style="color:{colors.muted}" href="{page}?oldid={card.wiki_revision}{anchor}">中文节译来源</a>　'
            f'<a style="color:{colors.muted}" href="{page}?action=history">贡献者</a>　'
            f'<a style="color:{colors.muted}" href="https://creativecommons.org/licenses/by-sa/4.0/">'
            'CC BY-SA 4.0</a>'
        )
        if weapon_card:
            data_source = ("Weapon data compiled by the RAVEN maintainer from gameplay and community guides"
                           if english else "武器数据由 RAVEN 维护者根据实际游玩与社区攻略整理")
            reference = "Cross-check reference" if english else "交叉核对参考"
            sources += (f'<br>{data_source} · <a style="color:{colors.muted}" '
                        f'href="https://beforethehunt.com/en/weapons">{reference} · Before The Hunt ↗</a>')
        if self.sources.text() != sources:
            self.sources.setText(sources)
        detail = card.encounter_details.get("en" if english else "zh")
        if detail:
            body += self.article_section(escape(detail["heading"]), escape(detail["text"]))
        falloff = card.weapon_stats.get("damage_by_distance") or {}
        distances = falloff.get("distances", [])
        series = []
        for row in falloff.get("rows", []):
            ammo = row["ammo"]
            series.append((ammo if english else WEAPON_AMMO_NAMES.get(ammo, ammo), row["values"]))
        self.reader.set_article(body, distances, series, english, changed_card)

    @staticmethod
    def image_group(card: Card) -> str:
        for group, (_, sections, _noun) in IMAGE_GROUPS.items():
            if any(section in card.filter_sections for section in sections):
                return group
        return ""

    @staticmethod
    def group_text(group: str) -> tuple[str, str]:
        label, _sections, noun = IMAGE_GROUPS.get(group, (group, (), "牌面"))
        return label, noun

    def group_cards(self, group: str) -> list[Card]:
        sections = IMAGE_GROUPS[group][1]
        return [card for card in self.cards
                if card.wiki_image and any(section in card.filter_sections for section in sections)]

    def enlarge_item(self) -> None:
        pixmap = self.banner.item.pixmap
        if pixmap is None:
            return
        dialog = RavenDialog(self, self.active_card.name + " · 图片预览")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = dialog.body
        layout.setContentsMargins(16, 14, 16, 16)
        view = QLabel()
        bounds = self.screen().availableGeometry().size() * .8
        limit = pixmap.size() if self.banner.item.kind == "scene" else QSize(1024, 640)
        if self.banner.item.kind == "badge":
            limit = QSize(128, 128)
            view.setStyleSheet("background: #181a1c; padding: 16px")
        view.setPixmap(pixmap.scaled(bounds.boundedTo(limit),
                                    Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation))
        layout.addWidget(view)
        dialog.open()

    def update_weapon_download(self):
        button = self.weapon_download
        compact = self.width() < 830
        progress = self.batch_state.get("weapons")
        text = "缓存预览图"
        short = "全部原图"
        tip = "缓存全部武器原图，跳过已有原图"
        if progress:
            done, total = progress
            short = f"{done}/{total}"
            text = tip = f"缓存中  {done}/{total}"
        elif self.weapon_result:
            cached, failed = self.weapon_result
            if failed:
                short = "重试"
                text = tip = f"重试 {failed} 张失败原图"
            else:
                short = "已缓存"
                text = tip = f"已缓存 {cached} 张原图"
        button.setEnabled(progress is None)
        button.setText(short if compact else text)
        button.setToolTip(tip)
        button.setAccessibleName(text)
        button.setIcon(QIcon() if compact else glyph("download", PALETTES[self.theme].ink))

    def size_cache_button(self):
        wide = self.width() >= 860 and bool(self.cache_art.text())
        self.cache_art.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if wide else Qt.ToolButtonIconOnly)
        self.cache_art.setFixedWidth(148 if wide else 28)

    def show_image(self, card: Card) -> None:
        group = self.image_group(card)
        item = group in ("weapons", "tools", "consumables", "target", "traits") or card.section == "弹药"
        available = self.images is not None and bool(card.wiki_image)
        pixmap = self.images.pixmap(card) if item and available else None
        legacy = bool(self.images and card.id in self.images.legacy_sources)
        previous = self.banner.item.kind if self.banner.item.pixmap is not None else None
        self.banner.set_item(pixmap, legacy=legacy)
        self.banner.item.setToolTip("点击查看完整图片")
        self.cache_art.setText({"target": "缓存目标高清图", "traits": "缓存特质图标"}.get(group, ""))
        if previous != (self.banner.item.kind if pixmap is not None else None):
            self.adjust_article()
        else:
            self.size_cache_button()
        weapon = group == "weapons" and self.images is not None
        self.weapon_download.setVisible(weapon)
        self.cache_art.setVisible(not weapon and item and available and (bool(group) or pixmap is None))
        if item:
            self.preview.hide()
            self.preview_column.hide()
            if weapon:
                self.update_weapon_download()
            elif available:
                label, noun = self.group_text(group) if group else ("弹药", "图像")
                busy = self.images.is_fetching(card) or (group and self.images.is_batching(group))
                action = f"缓存全部{label}{noun}" if group else "缓存弹药图像"
                error = self.images.errors.get(card.id)
                tip = f"正在{action}…" if busy else (f"{error}\n点击重试{action}" if error else action)
                self.cache_art.setIcon(glyph("download", PALETTES[self.theme].accent))
                self.cache_art.setEnabled(not busy)
                self.cache_art.setToolTip(tip)
                self.cache_art.setAccessibleName(tip)
            return
        if not available:
            self.preview.hide()
            self.preview_column.hide()
            return
        self.preview_column.show()
        self.preview.show()
        label, noun = self.group_text(group) if group else ("", "牌面")
        if group and self.images.is_batching(group):
            done, total = self.batch_state.get(group, (0, 0))
            self.preview.clear()
            self.preview.setText(f"正在缓存全部{label}{noun}…\n{done} / {total}")
            self.preview.setCursor(Qt.CursorShape.ArrowCursor)
            self.preview.setToolTip(f"正在从 Wiki 逐张获取{noun}并缓存到本地")
            self.set_preview_cached(False)
            return
        if self.images.is_fetching(card):
            self.preview.clear()
            self.preview.setText(f"正在获取{noun}…")
            self.preview.setCursor(Qt.CursorShape.ArrowCursor)
            self.preview.setToolTip(f"正在从 Wiki 获取{noun}")
            self.set_preview_cached(False)
            return
        pixmap = self.images.pixmap(card)
        if pixmap is not None:
            self.preview.show_pixmap(pixmap)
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
            self.preview.setToolTip(error or f"从 Wiki 缓存全部{label}{noun}")
        else:
            self.preview.setText("获取失败\n点击重试" if error else "点击获取牌面")
            self.preview.setToolTip(error or "从 Wiki 获取牌面并缓存到本地")
        self.preview.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_preview_cached(False)

    def set_preview_cached(self, cached: bool) -> None:
        if self.preview.property("cached") == cached:
            return
        self.preview.setProperty("cached", cached)
        self.preview.style().unpolish(self.preview)
        self.preview.style().polish(self.preview)

    def fetch_group(self, group: str) -> None:
        if self.images is not None and not self.images.is_batching(group):
            self.images.request_group(self.group_cards(group), group)
        self.refresh_batch_preview(group)

    def fetch_image(self) -> None:
        card = self.active_card
        if card is None or self.images is None or not card.wiki_image:
            return
        group = self.image_group(card)
        if group:
            self.fetch_group(group)
            return
        if self.images.is_fetching(card) or self.images.has(card):
            return
        self.images.forget_error(card)
        self.images.request(card)
        self.show_image(card)

    def batch_progress(self, group: str, done: int, total: int) -> None:
        self.batch_errors.pop(group, None)
        self.batch_state[group] = (done, total)
        self._show_batch_progress(group, done, total)
        self.refresh_batch_preview(group)

    def _show_batch_progress(self, group: str, done: int, total: int) -> None:
        label, noun = self.group_text(group)
        self.status.show_batch(f"正在缓存{label}{noun}", done, total)

    def batch_finished(self, group: str, cached: int, failed: int) -> None:
        self.batch_state.pop(group, None)
        if group == "weapons":
            self.weapon_result = (cached, failed)
        label, noun = self.group_text(group)
        message = f"{label}{noun}缓存完成：{cached} 张"
        if failed:
            message += f"，{failed} 张失败"
            self.batch_errors[group] = message
        else:
            self.batch_errors.pop(group, None)
        if self.batch_state:
            active_group, (done, total) = next(reversed(self.batch_state.items()))
            self._show_batch_progress(active_group, done, total)
        elif self.batch_errors:
            # A later successful batch must not hide a concurrent failure.
            self.status.show_failed("；".join(self.batch_errors.values()), persistent=True)
            self.batch_errors.clear()
        else:
            self.status.show_done(message)
        self.refresh_batch_preview(group)

    def refresh_batch_preview(self, group: str) -> None:
        if self.active_card and self.image_group(self.active_card) == group:
            self.show_image(self.active_card)

    def update_images(self, card_id: str) -> None:
        if not card_id:
            self.weapon_result = None
            self.batch_state.clear()
            self.batch_errors.clear()
        if self.active_card and (not card_id or self.active_card.id == card_id):
            self.render(self.active_card)

    def image_failed(self, card_id: str, message: str) -> None:
        if self.active_card and self.active_card.id == card_id:
            group = self.image_group(self.active_card)
            if group and self.images.is_batching(group):
                return
            noun = self.group_text(group)[1] if group else "牌面"
            self.show_image(self.active_card)
            self.status.show_failed(f"{noun}获取失败：{message}", persistent=True)

    def toggle_favorite(self) -> None:
        if self.active_card is not None:
            if self.status.status not in ("running", "done") and not self.status.persistent:
                self.status.clear()
            self.preferences.toggle_favorite(self.active_card.id)

    def restore_position(self) -> None:
        saved = self.preferences.geometry("main")
        if saved and self.restoreGeometry(saved):
            return
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.center() - self.rect().center())

    def remember_position(self) -> None:
        self.preferences.remember_window("main", self.saveGeometry())
