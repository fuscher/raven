from dataclasses import dataclass

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .accordion_gallery import AccordionGallery, AccordionGalleryItem, default_gallery_items
from .map_page import shape_icon
from .tarkov_map_view import MARKER_LAYERS, TarkovMapView, marker_count
from .theme import PALETTES, glyph
from .titlebar import CornerGrip


GALLERY_ITEMS = (
    AccordionGalleryItem(label="立交桥", alt="Interchange"),
    *default_gallery_items(12)[1:],
)


@dataclass(frozen=True)
class TarkovSection:
    key: str
    title: str
    icon: str
    description: str
    empty_title: str
    empty_hint: str


NAV_ITEMS = (
    TarkovSection(
        key="map",
        title="互动地图",
        icon="tarkov-map",
        description="查看地图底图、标记图层与定位信息。",
        empty_title="地图内容待接入",
        empty_hint="后续将在此接入地图画布与图层工具。",
    ),
    TarkovSection(
        key="tasks",
        title="任务总览",
        icon="tarkov-tasks",
        description="按商人或地图查看任务与进度。",
        empty_title="任务内容待接入",
        empty_hint="后续将在此接入任务列表与进度视图。",
    ),
    TarkovSection(
        key="reference",
        title="资料查询",
        icon="tarkov-reference",
        description="查询物品、武器、钥匙与商人信息。",
        empty_title="资料内容待接入",
        empty_hint="后续将在此接入分类检索与详情视图。",
    ),
    TarkovSection(
        key="settings",
        title="设置",
        icon="tarkov-settings",
        description="调整塔科夫模式的显示与快捷键偏好。",
        empty_title="设置内容待接入",
        empty_hint="后续将在此接入塔科夫模式的显示与快捷键选项。",
    ),
)


class LegendCard(QFrame):
    layer_toggled = Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("tarkovLegendCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(8)

        self.title = QLabel("图例")
        self.title.setObjectName("tarkovLegendTitle")
        layout.addWidget(self.title)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)

        self.rows: dict[str, QTreeWidgetItem] = {}
        self.tree = QTreeWidget()
        self.tree.setObjectName("tarkovLegendTree")
        self.tree.setAccessibleName("图例图注")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(1, 34)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tree.setFixedHeight(30 * len(MARKER_LAYERS) + 4)
        for key, label, color in MARKER_LAYERS:
            shape = "diamond" if key == "transits" else "square"
            item = QTreeWidgetItem([label, str(marker_count(key))])
            item.setIcon(0, shape_icon(color, shape))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked)
            item.setToolTip(0, f"显示或隐藏{label}")
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.tree.addTopLevelItem(item)
            self.rows[key] = item
        self.tree.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.tree)
        layout.addStretch(1)

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        key = item.data(0, Qt.ItemDataRole.UserRole)
        if key in self.rows:
            self.layer_toggled.emit(key, item.checkState(0) == Qt.CheckState.Checked)


class TarkovShell(QWidget):
    """塔科夫模式的主界面外壳：左侧导航 + 右侧占位内容。"""

    section_changed = Signal(int)

    def __init__(self, marker_store=None, parent=None):
        super().__init__(parent)
        self.marker_store = marker_store
        self.setObjectName("tarkovShell")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.current_index = 0
        self._palette = PALETTES["copper"]
        self.gallery = None
        self.map_stack = None
        self.map_gallery_view = None
        self.map_detail_view = None
        self.map_canvas = None
        self.back_button = None
        self.overview_button = None
        self.minimap_button = None
        self.calibrate_button = None
        self.cancel_calibration_button = None
        self.side_buttons_layout = None
        self.legend_card = None
        self.current_gallery_index = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.nav = QFrame()
        self.nav.setObjectName("tarkovNav")
        self.nav.setAccessibleName("塔科夫导航")
        self.nav.setFixedWidth(48)
        nav_layout = QVBoxLayout(self.nav)
        nav_layout.setContentsMargins(0, 6, 0, 6)
        nav_layout.setSpacing(2)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        for index, item in enumerate(NAV_ITEMS):
            button = QPushButton()
            button.setObjectName("tarkovNavButton")
            button.setAccessibleName(item.title)
            button.setAccessibleDescription(item.description)
            button.setToolTip(item.title)
            button.setCheckable(True)
            button.setFixedSize(48, 48)
            button.setIconSize(QSize(24, 24))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.nav_group.addButton(button, index)
            nav_layout.addWidget(button)
            self.buttons.append(button)
        nav_layout.addStretch(1)

        self.stack = QStackedWidget()
        self.stack.setObjectName("tarkovContent")
        self.stack.setAccessibleName("塔科夫页面内容")
        self.pages: list[QWidget] = []
        for item in NAV_ITEMS:
            page = self._build_page(item)
            self.stack.addWidget(page)
            self.pages.append(page)

        content = QWidget()
        content.setObjectName("tarkovContentWrap")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self.stack, 1)
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 0, 0)
        grip_row.setSpacing(0)
        grip_row.addStretch(1)
        self.grip = CornerGrip(self)
        grip_row.addWidget(self.grip, 0, Qt.AlignmentFlag.AlignBottom)
        content_layout.addLayout(grip_row)

        layout.addWidget(self.nav)
        layout.addWidget(content, 1)

        self.nav_group.idClicked.connect(self.set_current_index)
        self.set_current_index(0)

    def _build_page(self, item: TarkovSection) -> QWidget:
        if item.key == "map":
            return self._build_gallery_page(item)
        page = QWidget()
        page.setObjectName("tarkovPage")
        page.setAccessibleName(f"{item.title}页面")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(6)

        title = QLabel(item.title)
        title.setObjectName("tarkovPageTitle")
        description = QLabel(item.description)
        description.setObjectName("tarkovPageDescription")
        description.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addSpacing(16)

        empty = QFrame()
        empty.setObjectName("tarkovEmpty")
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(24, 32, 24, 32)
        empty_layout.setSpacing(8)
        empty_layout.addStretch(1)
        empty_title = QLabel(item.empty_title)
        empty_title.setObjectName("tarkovEmptyTitle")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_hint = QLabel(item.empty_hint)
        empty_hint.setObjectName("tarkovEmptyHint")
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_hint.setWordWrap(True)
        empty_layout.addWidget(empty_title)
        empty_layout.addWidget(empty_hint)
        empty_layout.addStretch(1)
        layout.addWidget(empty, 1)
        return page

    def _build_gallery_page(self, item: TarkovSection) -> QWidget:
        page = QWidget()
        page.setObjectName("tarkovPage")
        page.setAccessibleName(f"{item.title}页面")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        self.map_stack = QStackedWidget()
        self.map_stack.setObjectName("tarkovMapStack")

        self.map_gallery_view = QWidget()
        self.map_gallery_view.setObjectName("tarkovGalleryView")
        layout = QVBoxLayout(self.map_gallery_view)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(6)

        title = QLabel(item.title)
        title.setObjectName("tarkovPageTitle")
        description = QLabel(item.description)
        description.setObjectName("tarkovPageDescription")
        description.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addSpacing(16)

        self.gallery = AccordionGallery(
            items=GALLERY_ITEMS,
            default_index=2,
            expand_ratio=0.52,
            gap=8,
            radius=12,
            duration=500,
            trigger="hover",
        )
        self.gallery.set_theme(self._palette)
        self.gallery.item_activated.connect(self._open_gallery_item)
        layout.addWidget(self.gallery, 1)

        self.map_detail_view = self._build_map_detail_view()
        self.map_stack.addWidget(self.map_gallery_view)
        self.map_stack.addWidget(self.map_detail_view)
        self.map_stack.setCurrentWidget(self.map_gallery_view)
        page_layout.addWidget(self.map_stack, 1)
        return page

    def _build_map_detail_view(self) -> QWidget:
        view = QWidget()
        view.setObjectName("tarkovMapDetail")
        view.setAccessibleName("互动地图内容")
        layout = QHBoxLayout(view)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        self.map_canvas = TarkovMapView(marker_store=self.marker_store)
        self.map_canvas.set_theme(self._palette)
        self.map_canvas.setAccessibleName("地图画布")
        layout.addWidget(self.map_canvas, 7)

        side = QWidget()
        side.setObjectName("tarkovMapSide")
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(12)

        nav_row = QHBoxLayout()
        nav_row.setContentsMargins(0, 0, 0, 0)
        nav_row.setSpacing(4)
        self.side_buttons_layout = nav_row

        self.overview_button = QPushButton("地图总览")
        self.overview_button.setObjectName("tarkovSideButton")
        self.overview_button.setAccessibleName("地图总览")
        self.overview_button.setToolTip("地图总览")
        self.overview_button.setFixedHeight(32)
        self.overview_button.setCursor(Qt.CursorShape.PointingHandCursor)

        self.minimap_button = QPushButton("小地图")
        self.minimap_button.setObjectName("tarkovSideButton")
        self.minimap_button.setAccessibleName("小地图")
        self.minimap_button.setToolTip("小地图")
        self.minimap_button.setFixedHeight(32)
        self.minimap_button.setCursor(Qt.CursorShape.PointingHandCursor)

        self.back_button = QPushButton("返回")
        self.back_button.setObjectName("tarkovBackButton")
        self.back_button.setAccessibleName("返回画廊选择")
        self.back_button.setToolTip("返回画廊选择")
        self.back_button.setFixedSize(44, 32)
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self._return_to_gallery)

        nav_row.addWidget(self.overview_button, 1)
        nav_row.addWidget(self.minimap_button, 1)
        nav_row.addWidget(self.back_button, 0)
        side_layout.addLayout(nav_row)

        calibration_row = QHBoxLayout()
        calibration_row.setContentsMargins(0, 0, 0, 0)
        calibration_row.setSpacing(4)
        self.calibrate_button = QPushButton("手动校准")
        self.calibrate_button.setObjectName("tarkovSideButton")
        self.calibrate_button.setAccessibleName("手动校准")
        self.calibrate_button.setToolTip("手动校准图注位置")
        self.calibrate_button.setFixedHeight(32)
        self.calibrate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.calibrate_button.clicked.connect(self._toggle_calibration)
        self.cancel_calibration_button = QPushButton("取消")
        self.cancel_calibration_button.setObjectName("tarkovSideButton")
        self.cancel_calibration_button.setAccessibleName("取消校准")
        self.cancel_calibration_button.setToolTip("取消校准并恢复图注位置")
        self.cancel_calibration_button.setFixedSize(44, 32)
        self.cancel_calibration_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_calibration_button.clicked.connect(self._cancel_calibration)
        self.cancel_calibration_button.hide()
        calibration_row.addWidget(self.calibrate_button, 1)
        calibration_row.addWidget(self.cancel_calibration_button, 0)
        side_layout.addLayout(calibration_row)

        self.legend_card = LegendCard()
        self.legend_card.layer_toggled.connect(self.map_canvas.set_layer_visible)
        side_layout.addWidget(self.legend_card, 1)
        layout.addWidget(side, 3)
        return view

    def _open_gallery_item(self, index: int) -> None:
        self.current_gallery_index = index
        if self.map_stack is not None and self.map_detail_view is not None:
            self.map_stack.setCurrentWidget(self.map_detail_view)

    def _return_to_gallery(self) -> None:
        if self.map_canvas is not None and self.map_canvas.calibration_active:
            self._cancel_calibration()
        if self.map_stack is not None and self.map_gallery_view is not None:
            self.map_stack.setCurrentWidget(self.map_gallery_view)
            if self.gallery is not None:
                self.gallery.refresh_layout()
                self.gallery.panels[self.gallery.active_index].setFocus(
                    Qt.FocusReason.OtherFocusReason
                )

    def _toggle_calibration(self) -> None:
        if self.map_canvas is None:
            return
        if self.map_canvas.calibration_active:
            self.map_canvas.confirm_calibration()
            self._sync_calibration_ui(False)
        else:
            self.map_canvas.start_calibration()
            self._sync_calibration_ui(True)

    def _cancel_calibration(self) -> None:
        if self.map_canvas is None:
            return
        self.map_canvas.cancel_calibration()
        self._sync_calibration_ui(False)

    def _sync_calibration_ui(self, active: bool) -> None:
        if self.calibrate_button is not None:
            self.calibrate_button.setText("确认" if active else "手动校准")
            self.calibrate_button.setAccessibleName("确认校准" if active else "手动校准")
            self.calibrate_button.setToolTip(
                "确认并更新图注位置" if active else "手动校准图注位置"
            )
        if self.cancel_calibration_button is not None:
            self.cancel_calibration_button.setVisible(active)

    def set_current_index(self, index: int) -> None:
        if not 0 <= index < len(NAV_ITEMS):
            return
        changed = index != self.current_index
        if changed and index != 0 and self.map_canvas is not None and self.map_canvas.calibration_active:
            self._cancel_calibration()
        self.current_index = index
        self.stack.setCurrentIndex(index)
        button = self.nav_group.button(index)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        self.sync_icons()
        if changed:
            self.section_changed.emit(index)

    def sync_icons(self, palette=None) -> None:
        if isinstance(palette, str):
            palette = PALETTES[palette]
        if palette is not None:
            self._palette = palette
        for index, button in enumerate(self.buttons):
            color = self._palette.accent if index == self.current_index else self._palette.muted
            button.setIcon(glyph(NAV_ITEMS[index].icon, color))
        if self.gallery is not None:
            self.gallery.set_theme(self._palette)
        if self.map_canvas is not None:
            self.map_canvas.set_theme(self._palette)
