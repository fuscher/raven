from html import escape
from math import cos, pi, sin
from urllib.parse import quote

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QKeySequence, QPainter, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QListWidget,
    QMenu,
    QTextBrowser,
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
from .theme import PALETTES, glyph, raven_mark, stylesheet, wordmark
from .images import ImageCache, local_pixmap
from .library import CATEGORY_TREE, Card, Preferences
from .map_page import MapPage
from .settings import SettingsPage
from .status_mark import StatusLine
from .tarkov_shell import TarkovShell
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


class CategoryMenu(QMenu):
    """圆角浮层菜单；由样式表提供条目尺寸，这里负责绘制背景、选中态与图标。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._colors = PALETTES["copper"]
        self.setObjectName("categoryMenu")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)

    def set_theme(self, palette) -> None:
        self._colors = palette
        for action in self.actions():
            submenu = action.menu()
            if submenu is not None and hasattr(submenu, "set_theme"):
                submenu.set_theme(palette)
        self.update()

    def paintEvent(self, event):
        colors = self._colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(colors.line_strong), 1))
        painter.setBrush(QColor(colors.panel_alt))
        painter.drawRoundedRect(frame, colors.radius, colors.radius)
        active = self.activeAction()
        for action in self.actions():
            box = self.actionGeometry(action)
            if action.isSeparator():
                painter.setPen(QPen(QColor(colors.line), 1))
                painter.drawLine(box.left() + 8, box.center().y(), box.right() - 8, box.center().y())
                continue
            selected = bool(action.property("selected"))
            branch = bool(action.property("branch"))
            highlighted = action is active
            if highlighted:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(colors.selected))
                painter.drawRoundedRect(QRectF(box.adjusted(1, 1, -1, -1)),
                                        colors.radius_sm, colors.radius_sm)
            text = action.text()
            if text.startswith("✓ "):
                text = text[2:]
            if not action.isEnabled():
                text_color = colors.muted
            elif highlighted or selected:
                text_color = colors.accent
            else:
                text_color = colors.text
            if selected and not branch:
                glyph("check", colors.accent).paint(
                    painter, box.left() + 8, box.center().y() - 7, 14, 14)
            text_left = box.left() + 28
            text_right = box.right() - (26 if action.menu() else 8)
            face = self.font()
            face.setBold(highlighted or selected)
            painter.setFont(face)
            label = QFontMetrics(face).elidedText(
                text, Qt.TextElideMode.ElideRight, max(0, text_right - text_left))
            painter.setPen(QColor(text_color))
            painter.drawText(QRect(text_left, box.top(), max(0, text_right - text_left), box.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            if action.menu():
                chevron = colors.accent if (highlighted or selected) else colors.muted
                glyph("chevron", chevron).paint(
                    painter, box.right() - 24, box.center().y() - 7, 14, 14)


class CategoryButton(QToolButton):
    """两级分类菜单；未选择任何分类时表示显示全部资料。"""

    changed = Signal()

    def __init__(self, tree=CATEGORY_TREE, parent=None):
        super().__init__(parent)
        self._selected: tuple[str, tuple[str, ...]] | None = None
        self._actions = []
        self._branches = []
        self._colors = PALETTES["copper"]
        self._menu_open = False
        self.setObjectName("categoryButton")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.setAccessibleName("资料分类")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        menu = CategoryMenu(self)
        self._all_action = menu.addAction("全部分类", self.clear)
        menu.addSeparator()
        for label, children in tree:
            if children:
                submenu = CategoryMenu(menu)
                branch = menu.addMenu(submenu)
                branch.setText(label)
                branch.setProperty("branch", True)
                child_actions = []
                for child_label, sections in children:
                    child_actions.append(self._add_action(submenu, child_label, sections))
                self._branches.append((branch, child_actions))
            else:
                self._add_action(menu, label, (label,))
        self.setMenu(menu)
        menu.aboutToShow.connect(self._on_menu_show)
        menu.aboutToHide.connect(self._on_menu_hide)
        self._sync()

    def _add_action(self, menu, label: str, sections):
        action = menu.addAction(label)
        action.setData((label, tuple(sections)))
        action.triggered.connect(lambda checked=False, action=action: self._activate(action))
        self._actions.append(action)
        return action

    def set_theme(self, palette) -> None:
        self._colors = palette
        menu = self.menu()
        if isinstance(menu, CategoryMenu):
            menu.set_theme(palette)
        self.update()

    def _on_menu_show(self) -> None:
        self._menu_open = True
        self.update()

    def _on_menu_hide(self) -> None:
        self._menu_open = False
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        colors = self._colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        active = self._selected is not None
        hovered = self.underMouse()
        background, border, text_color, chevron = (
            colors.field, colors.line, colors.text, colors.muted)
        if active:
            background, border, text_color, chevron = (
                colors.accent_soft, colors.accent, colors.accent, colors.accent)
        if hovered:
            background = colors.hover
            border = colors.accent if active else colors.line_strong
        if self.isDown() or self._menu_open:
            background = colors.sunken
        if self.hasFocus():
            border = colors.accent
        painter.setPen(QPen(QColor(border), 1))
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(frame, colors.radius_sm, colors.radius_sm)
        left = 11 if self.objectName() == "compactCategory" else 12
        text_right = self.width() - 28
        face = self.font()
        face.setBold(active)
        painter.setFont(face)
        label = QFontMetrics(face).elidedText(
            self.text(), Qt.TextElideMode.ElideRight, max(0, text_right - left))
        painter.setPen(QColor(text_color))
        painter.drawText(QRect(left, 0, max(0, text_right - left), self.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        glyph("chevron-down", chevron).paint(
            painter, self.width() - 24, (self.height() - 14) // 2, 14, 14)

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
        selected = self._selected
        for action in self._actions:
            data = action.data()
            active = selected == data
            action.setProperty("selected", active)
            action.setText(("✓ " if active else "") + data[0])
        self._all_action.setProperty("selected", selected is None)
        for branch, child_actions in self._branches:
            branch.setProperty("selected", any(
                child.property("selected") for child in child_actions))
        if selected:
            label = selected[0]
            self.setText(label)
            self.setToolTip(f"当前分类：{label}\n再次点击当前分类可取消筛选")
        else:
            self.setText("全部分类")
            self.setToolTip("全部分类\n点击选择分类")
        self.update()


class ReferenceWindow(QWidget):
    module_changed = Signal(bool)

    def __init__(self, cards: list[Card], preferences: Preferences, compact: bool = False,
                 cache: WikiCache | None = None, images: ImageCache | None = None,
                 maps: WikiMapCache | None = None):
        super().__init__()
        self.theme = preferences.options["theme"]
        self.cards = cards
        self.cache = cache
        self.images = images
        self.maps = maps
        self.batch_state: dict[str, tuple[int, int]] = {}
        self.batch_errors: dict[str, str] = {}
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
            area = QApplication.primaryScreen().availableGeometry()
            self.resize(min(1120, area.width() - 40), min(740, area.height() - 40))

        frame = WindowLayout(self)
        frame.setContentsMargins(0, 0, 0, 0)
        frame.setSpacing(0)
        self.header = HeaderBar(self, "关闭速查窗" if compact else "关闭")
        if compact:
            # A docked lookup window only needs to close; minimizing a tool
            # window leaves it hard to bring back.
            self.header.minimize.hide()
            self.header.maximize.hide()
        frame.addWidget(self.header)
        content = QWidget()
        frame.addWidget(content, 1)
        layout = QVBoxLayout(content)
        self.body_layout = layout
        margins = (12, 10, 12, 10) if compact else (20, 6, 20, 8)
        self.hunt_margins = margins
        layout.setContentsMargins(*margins)
        layout.setSpacing(8)

        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.tabs.currentChanged.connect(self.header.tabs.setCurrentIndex)
        self.header.tabs.currentChanged.connect(self.select_tab)
        self.window_button = QPushButton("隐藏" if compact else "打开速查窗")
        if not compact:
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

            actions = QWidget()
            actions.setObjectName("headerActions")
            action_row = QHBoxLayout(actions)
            action_row.setContentsMargins(0, 3, 10, 3)
            action_row.setSpacing(6)
            self.window_button.setFixedHeight(30)
            self.window_button.setToolTip("在桌面打开可置顶的速查窗")
            self.settings_button = SettingsButton()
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
            action_row.addWidget(self.window_button)
            action_row.addWidget(self.settings_button)
            self.header.set_actions(actions)
            if cache:
                cache.changed.connect(self.update_cache)
            if images:
                images.changed.connect(self.update_images)
                images.failed.connect(self.image_failed)
                images.batch_progress.connect(self.batch_progress)
                images.batch_finished.connect(self.batch_finished)
        else:
            self.window_button.setObjectName("toggle")
            self.window_button.setFixedSize(58, 30)
            brand = QWidget()
            brand.setObjectName("headerBrand")
            brand_row = QHBoxLayout(brand)
            brand_row.setContentsMargins(2, 3, 12, 3)
            brand_row.setSpacing(7)
            mark = raven_mark(18)
            if not mark.isNull():
                emblem = QLabel()
                emblem.setFixedSize(18, 18)
                emblem.setPixmap(mark)
                brand_row.addWidget(emblem, 0, Qt.AlignmentFlag.AlignVCenter)
            tagline = QLabel("速查")
            tagline.setObjectName("headerMeta")
            brand_row.addWidget(tagline)
            self.header.set_brand(brand)

            actions = QWidget()
            actions.setObjectName("headerActions")
            action_row = QHBoxLayout(actions)
            action_row.setContentsMargins(0, 3, 10, 3)
            action_row.addWidget(self.window_button)
            self.header.set_actions(actions)

        layout.addWidget(self.tabs, 1)
        self.hunt_selected = True
        self.tarkov_shell = None
        if not compact:
            self.tarkov_shell = TarkovShell(
                marker_store=preferences.path.parent / "tarkov-markers.json",
                preferences=preferences,
            )
            layout.addWidget(self.tarkov_shell, 1)
            self.tarkov_shell.hide()
            self.header.maximized_changed.connect(self.tarkov_shell.grip.setHidden)
        library = QWidget()
        library_layout = QVBoxLayout(library)
        library_layout.setContentsMargins(0, 8 if compact else 12, 0, 0)
        self.tabs.addTab(library, "资料" if compact else "资料库")
        self.header.tabs.addTab("资料" if compact else "资料库")
        library_layout.setSpacing(8 if compact else 10)

        self.search = QLineEdit()
        self.search.setAccessibleName("搜索资料")
        self.search.setPlaceholderText("搜索名称、类型或别名")
        self.search.setClearButtonEnabled(True)
        self.search.installEventFilter(self)
        self.find = QShortcut(QKeySequence("Ctrl+K"), library)
        self.tabs.currentChanged.connect(lambda index: self.find.setEnabled(index == 0))
        self.find.activated.connect(self.focus_search)
        self.favorites_only = QPushButton("仅收藏")
        self.favorites_only.setCheckable(True)
        search_row = QHBoxLayout()
        if compact:
            self.section = CategoryButton()
            self.section.setObjectName("compactCategory")
            self.section.setFixedWidth(104)
            search_row.addWidget(self.section)
            self.search.setPlaceholderText("搜索资料")
            for control in (self.section, self.search, self.favorites_only):
                control.setFixedHeight(30)
        else:
            self.search.setPlaceholderText("搜索中文名、英文名或别名")
            self.search_icon = self.search.addAction(glyph("search", PALETTES[self.theme].muted),
                                                     QLineEdit.ActionPosition.LeadingPosition)
            self.search_icon.triggered.connect(self.focus_search)
            self.favorites_only.setFixedWidth(104)
            for control in (self.search, self.favorites_only):
                control.setFixedHeight(36)
            search_row.setSpacing(8)
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.favorites_only)
        library_layout.addLayout(search_row)

        self.entries = QListWidget()
        self.entries.setObjectName("results")
        self.entries.setAccessibleName("搜索结果")
        self.entries.setMouseTracking(True)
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
        label = QLabel("资料索引")
        label.setObjectName("indexTitle")
        self.result_count = QLabel()
        self.result_count.setObjectName("indexCount")
        index_heading.addWidget(label)
        index_heading.addStretch()
        index_heading.addWidget(self.result_count)
        index_layout.addLayout(index_heading)
        index_layout.addWidget(self.entries, 1)
        self.entries.setItemDelegate(EntryDelegate(self))
        if compact:
            listing.hide()
        else:
            self.section = CategoryNavigation(cards, listing, self.entries)
            self.index_panel = self.section
            body.addWidget(self.index_panel)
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
        if compact:
            self.banner.setFixedHeight(84)
            self.article.setContentsMargins(10, 8, 10, 8)
            self.favorite_button.setObjectName("pagerButton")
            self.favorite_button.setFixedSize(29, 25)
        else:
            self.favorite_button.setMinimumWidth(84)
            language_row = QHBoxLayout()
            language_row.setSpacing(4)
            self.artwork = QLabel()
            self.artwork.setTextFormat(Qt.TextFormat.RichText)
            self.artwork.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                                 Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
            self.artwork.setOpenExternalLinks(True)
            self.artwork.setToolTip("在浏览器打开 Wiki 图片页及其版权说明")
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
        self.reader = QTextBrowser()
        self.reader.setOpenExternalLinks(True)
        self.reader.setMinimumSize(0, 0)
        self.reader.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        if compact:
            self.article.addWidget(self.reader, 1)
        else:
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
        if not compact:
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

        self.map_page = MapPage(preferences, compact, maps=maps)
        map_label = "标记" if compact else "地图"
        self.tabs.addTab(self.map_page, map_label)
        self.header.tabs.addTab(map_label)
        if not compact:
            self.settings = SettingsPage(preferences, cache, cards, images=images, maps=maps)
            settings_index = self.tabs.addTab(self.settings, "设置")
            self.tabs.setTabVisible(settings_index, False)
            self.header.tabs.addTab("设置")
            self.header.tabs.setTabVisible(settings_index, False)
            self.previous_tab = 0
            self.settings_button.toggled.connect(self.toggle_settings)
            self.tabs.currentChanged.connect(
                lambda index: self.settings_button.setChecked(index == settings_index)
            )
            self.tabs.currentChanged.connect(self.sync_tab_icons)
        preferences.option_changed.connect(self.apply_option)

        self.status = StatusLine()
        self.hotkey_error = ""
        self.hotkey_available = True
        self.shortcut = None
        self.footer_bar = QWidget()
        footer = QHBoxLayout(self.footer_bar)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(10)
        if compact:
            layout.addWidget(self.status)
            self.shortcut = QLabel()
            self.shortcut.setWordWrap(True)
            self.shortcut.setObjectName("shortcut")
            footer.addWidget(self.shortcut, 1)
            self.pager = QWidget()
            pager_row = QHBoxLayout(self.pager)
            pager_row.setContentsMargins(0, 0, 0, 0)
            pager_row.setSpacing(5)
            pager_row.addWidget(self.favorite_button)
            pager_row.addSpacing(4)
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
        else:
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
        if compact:
            layout.addWidget(self.footer_bar)
        else:
            # Share the existing footer baseline, so a batch never resizes the reader.
            bottom = QHBoxLayout()
            bottom.setSpacing(12)
            bottom.addWidget(self.status, 1, Qt.AlignmentFlag.AlignVCenter)
            bottom.addWidget(self.footer_bar)
            layout.addLayout(bottom)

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
        if cache and not compact:
            self.update_cache()
        self.restore_position()

    def select_game(self, index: int) -> None:
        if self.hunt_selected == (index == 0):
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
        self.settings_button.setVisible(self.hunt_selected)
        self.window_button.setVisible(self.hunt_selected)
        if self.shortcut is not None:
            self.shortcut.setVisible(self.hunt_selected and self.hotkey_available)
        if not self.compact:
            self.library_hint.setVisible(self.hunt_selected and self.tabs.currentIndex() == 0)
        self.find.setEnabled(self.hunt_selected and self.tabs.currentIndex() == 0)
        self.module_changed.emit(self.hunt_selected)

    def select_tab(self, index: int) -> None:
        if index >= 0 and index != self.tabs.currentIndex():
            self.tabs.setCurrentIndex(index)

    def sync_tab_icons(self, index: int) -> None:
        if self.compact:
            return
        palette = PALETTES[self.theme]
        for position, name in ((0, "book"), (1, "map")):
            icon = glyph(name, palette.accent if position == index else palette.muted)
            self.tabs.setTabIcon(position, icon)
            self.header.tabs.setTabIcon(position, icon)

    def toggle_settings(self, opened: bool) -> None:
        if opened:
            if self.tabs.currentWidget() is not self.settings:
                self.previous_tab = self.tabs.currentIndex()
                self.tabs.setCurrentWidget(self.settings)
        elif self.tabs.currentWidget() is self.settings:
            self.tabs.setCurrentIndex(self.previous_tab)

    def apply_option(self, key):
        if key == "theme":
            self.theme = self.preferences.options[key]
            self.apply_appearance()
            if self.active_card:
                self.display(self.entries.currentRow())
        if self.compact and key == "topmost":
            visible = self.isVisible()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.preferences.options[key])
            if visible:
                self.show()

    def apply_appearance(self):
        palette = PALETTES[self.theme]
        self.section.set_theme(palette)
        self.status.set_colors(palette.accent, palette.success, palette.danger, palette.text)
        if not self.compact:
            self.tabs.setIconSize(QSize(16, 16))
            self.sync_tab_icons(self.tabs.currentIndex())
            self.brand_mark.setPixmap(raven_mark(22))
            self.wordmark.setPixmap(wordmark(palette.text, 17))
            self.window_button.setIcon(glyph("window", palette.text))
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
        self.article.setSpacing(6 if tight else 10)
        margin = 12 if tight else (16 if narrow else 24)
        self.article.setContentsMargins(margin, 6 if tight else 12, margin, 8 if tight else 14)
        height = 76 if tight else (100 if dense else (104 if narrow else 122))
        if self.banner.item.pixmap is not None:
            height = 96 if tight else (122 if narrow or dense else 148)
            if self.banner.item.kind == "scene":
                height = 108 if tight else (136 if narrow else 166)
            elif self.banner.item.kind == "badge":
                height = 96 if tight else (118 if narrow or dense else 132)
        self.banner.setFixedHeight(height)

    def resizeEvent(self, event):
        if not self.compact and hasattr(self, "article"):
            self.adjust_article()
        super().resizeEvent(event)

    def focus_search(self):
        self.show_index()
        self.search.setFocus()
        self.search.selectAll()

    def show_index(self):
        if not self.compact and self.section.opened:
            self.section.switch(focus=False)

    def clear_filters(self):
        self.search.clear()
        self.section.clear()
        self.favorites_only.setChecked(False)
        self.focus_search()

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.navigate(1 if event.key() == Qt.Key.Key_Down else -1)
                return True
            if event.key() == Qt.Key.Key_Escape and self.search.text():
                self.search.clear()
                return True
        return super().eventFilter(watched, event)

    def set_hotkey_available(self, available: bool) -> None:
        self.hotkey_available = available
        label = self.preferences.options["hotkey"]
        description = f"{label}  显示或隐藏速查窗"
        if self.compact:
            self.shortcut.setVisible(self.hunt_selected and available)
            if available:
                self.shortcut.setText(label)
                self.shortcut.setToolTip(description)
                self.shortcut.setAccessibleName(description)
            else:
                self.shortcut.setText("")
                self.shortcut.setToolTip("")
                self.shortcut.setAccessibleName("")
            return
        if available:
            if self.hotkey_error and self.status.message() == self.hotkey_error:
                self.status.clear()
            self.hotkey_error = ""
            return
        message = f"速查窗快捷键 {label} 注册失败，请在设置中更换快捷键。"
        self.hotkey_error = message
        self.status.show_failed(message)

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
        if not self.compact:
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
        if self.compact:
            self.counter.setText(f"{row + 1} / {len(self.matches)}")
            self.favorite_button.setVisible(self.active_card is not None)
            for button in self.page_buttons:
                button.setEnabled(len(self.matches) > 1)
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
        if not self.compact:
            self.favorite_button.setText(action)

    def update_translation(self, card_id):
        if self.active_card and self.active_card.id == card_id:
            self.render(self.active_card)

    def article_section(self, heading, text):
        colors = PALETTES[self.theme]
        title = f'<p style="color:{colors.accent};font-size:14px;margin:8px 0 4px"><b>◆　{heading}</b></p>'
        return title + (f'<p style="line-height:160%;margin:0 0 16px">{text}</p>' if text else "")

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
    def target_pairs(card: Card, english: bool) -> list[tuple[str, str]]:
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
        if card.multipliers:
            for key, label_en, label_zh in (("head", "Head", "头部"), ("chest", "Chest", "胸部"),
                                            ("arms", "Arms", "手臂"), ("legs", "Legs", "腿部")):
                if key not in card.multipliers:
                    continue
                value = card.multipliers[key]
                shown = "—" if value is None else f"×{value:g}"
                pairs.append((label_en if english else label_zh, shown))
        return pairs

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

    def weapon_stats_html(self, card: Card, english: bool = False) -> str:
        colors = PALETTES[self.theme]
        rows = self.weapon_stat_rows(card)
        pairs: list[tuple[str, str]] = []
        if card.ammo_type and card.ammo_type_en != "Melee":
            ammo = card.ammo_type_en if english and card.ammo_type_en else card.ammo_type
            pairs.append(("Ammo" if english else "弹药", ammo))
        if card.slot_size:
            pairs.append(("Slots" if english else "栏位",
                          str(card.slot_size) if english else f"{card.slot_size} 格"))
        price = f"${card.price:,}" if card.price is not None else ("Not sold" if english else "不在售")
        pairs.append(("Price" if english else "价格", price))
        for label in ("Damage", "Rate of fire", "Cycle time", "Reload", "Velocity", "Drop range",
                      "Recoil", "Spread", "Sway", "Loaded", "Reserve",
                      "Light melee", "Heavy melee", "Light melee stamina", "Heavy melee stamina"):
            raw = rows.get(label, "")
            if not raw:
                continue
            zh, en = WEAPON_STAT_LABELS[label]
            pairs.append((en if english else zh, self.weapon_unit_value(label, raw, english)))

        def heading(text: str) -> str:
            return (f'<p style="color:{colors.accent};font-size:14px;margin:10px 0 4px">'
                    f'<b>◆　{escape(text)}</b></p>')

        sections = [heading("Weapon stats" if english else "基础参数"), self.stats_table(pairs)]

        falloff = (card.weapon_stats or {}).get("damage_by_distance") or {}
        distances = [str(value) for value in falloff.get("distances") or []]
        fall_rows = falloff.get("rows") or []
        if distances and fall_rows:
            sections.append(heading(
                "Damage falloff (chest, distance in m)" if english
                else "伤害衰减（躯干，距离：米）"
            ))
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

    def render(self, card):
        card = self.preferences.translated_card(card)
        colors = PALETTES[self.theme]
        summary = escape(card.summary).replace("\n", "<br>")
        stats = self.stat_lines(card)
        weapon_card = bool(card.ammo_type and card.weapon_stats)
        body = f'<p style="line-height:135%">{summary}</p>'
        if weapon_card:
            body += self.weapon_stats_html(card)
        elif stats:
            body += '<p style="line-height:150%">' + "<br>".join(stats) + "</p>"
        if not self.compact:
            colors = PALETTES[self.theme]
            page = "https://huntshowdown.wiki.gg/wiki/" + quote(card.wiki_page)
            local_art = local_pixmap(card)
            self.artwork.setVisible(bool(card.wiki_image) or local_art is not None)
            self.show_image(card)
            if card.wiki_image:
                source = self.images.legacy_sources.get(card.id, card.wiki_image) if self.images else card.wiki_image
                image_path = quote(source.replace(" ", "_"), safe=":")
                group = self.image_group(card)
                noun = "图像" if card.section == "弹药" else self.group_text(group)[1]
                self.artwork.setText(f'<a style="color:{colors.accent}" '
                                     f'href="https://huntshowdown.wiki.gg/wiki/{image_path}">Wiki {noun} ↗</a>')
                self.artwork.setToolTip("在浏览器打开 Wiki 图片页及其版权说明")
            elif local_art is not None:
                self.artwork.setText(f'<span style="color:{colors.muted}">本地示意图 · 无 Wiki 图像</span>')
                self.artwork.setToolTip("由 RAVEN 本地绘制，未使用第三方图像素材")
            anchor = f"#{quote(card.wiki_anchor)}" if card.wiki_anchor else ""
            item = self.cache.cached_item(card) if self.cache else None
            english_url = page + anchor
            if self.english.isChecked():
                if item:
                    english_url = f'{page}?oldid={item["revision"]}{anchor}'
                    intro = escape(item["text"]).replace("\n", "<br>")
                    body = f'<p style="line-height:145%">{intro}</p>'
                else:
                    body = (f'<p style="color:{colors.muted}">这条资料还没有英文缓存。'
                            '可在「设置 → 离线资料」更新所属板块，或打开下方的 Wiki 原文。</p>')
                if weapon_card:
                    body += self.weapon_stats_html(card, True)
                elif stats:
                    body += self.article_section("Base stats", "") + self.stats_table(self.target_pairs(card, True))
            else:
                notes = escape(card.notes).replace("\n", "<br>")
                body = self.article_section("特质效果" if card.section in TRAIT_SECTIONS else "要点", summary)
                if weapon_card:
                    body += self.weapon_stats_html(card)
                elif stats:
                    body += self.article_section("基础数据", "") + self.stats_table(self.target_pairs(card, False))
                if notes:
                    body += self.article_section("补充说明", notes)
            sources = (
                f'<a style="color:{colors.accent}" href="{english_url}">Wiki 英文原文 ↗</a>　'
                f'<a style="color:{colors.muted}" href="{page}?oldid={card.wiki_revision}{anchor}">中文节译来源</a>　'
                f'<a style="color:{colors.muted}" href="{page}?action=history">贡献者</a>　'
                f'<a style="color:{colors.muted}" href="https://creativecommons.org/licenses/by-sa/4.0/">'
                'CC BY-SA 4.0</a>'
            )
            if self.sources.text() != sources:
                self.sources.setText(sources)
        if self.reader.property("content") != body:
            self.reader.setProperty("content", body)
            self.reader.setHtml(body)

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
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle(self.active_card.name + " · 图片预览")
        layout = QVBoxLayout(dialog)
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
        tip = "缓存全部武器原图，升级旧缩略图并跳过已有原图"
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
        if self.compact:
            return
        group = self.image_group(card)
        item = group in ("weapons", "tools", "consumables", "target", "traits") or card.section == "弹药"
        available = self.images is not None and bool(card.wiki_image)
        pixmap = self.images.pixmap(card) if item and available else local_pixmap(card)
        legacy = bool(self.images and card.id in self.images.legacy_sources)
        previous = self.banner.item.kind if self.banner.item.pixmap is not None else None
        self.banner.set_item(pixmap, legacy=legacy)
        self.banner.item.setToolTip("本地示意图 · 点击放大" if not card.wiki_image else "点击查看完整图片")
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
            self.preview.setToolTip(error or f"从 Wiki 获取全部{label}{noun}并缓存到本地")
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
