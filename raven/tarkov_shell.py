from dataclasses import dataclass

from PySide6.QtCore import QSize, Qt, QSignalBlocker, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .accordion_gallery import AccordionGallery, AccordionGalleryItem, default_gallery_items
from .hotkey import TARKOV_SHORTCUTS, shortcut_codes, shortcut_conflicts
from .map_page import shape_icon
from .settings import ShortcutEdit
from .tarkov_map_view import (
    DEFAULT_KIND_BY_LAYER,
    INTERCHANGE_MAPS,
    KINDS_BY_LAYER,
    MARKER_COLORS,
    MARKER_LAYERS,
    TarkovMapView,
    kind_label,
    layer_label,
    marker_count,
)
from .theme import PALETTES, glyph
from .titlebar import CornerGrip
from .watcher import default_screenshot_directory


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

    def set_counts(self, counts: dict[str, int]) -> None:
        for key, item in self.rows.items():
            item.setText(1, str(counts.get(key, 0)))


class MarkerCard(QFrame):
    """当前楼层的标记列表与增删改表单。"""

    def __init__(self, map_view: TarkovMapView, parent=None):
        super().__init__(parent)
        self.map_view = map_view
        self._editing_id: str | None = None
        self.setObjectName("tarkovMarkerCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(8)

        self.title = QLabel("标记管理")
        self.title.setObjectName("tarkovMarkerTitle")
        layout.addWidget(self.title)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)

        self.tree = QTreeWidget()
        self.tree.setObjectName("tarkovMarkerTree")
        self.tree.setAccessibleName("当前楼层标记")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(1, 86)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tree.setMinimumHeight(96)
        self.tree.itemSelectionChanged.connect(self._update_actions)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self.tree, 1)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(4)
        self.add_button = self._make_button("添加", "添加标记", "在当前楼层添加新标记")
        self.add_button.clicked.connect(self.start_add)
        self.edit_button = self._make_button("编辑", "编辑标记", "编辑选中的标记")
        self.edit_button.clicked.connect(self.start_edit)
        self.delete_button = self._make_button("删除", "删除标记", "删除选中的标记")
        self.delete_button.clicked.connect(self.delete_selected)
        self.reset_button = self._make_button("恢复默认", "恢复默认标记", "恢复内置默认标记")
        self.reset_button.clicked.connect(self.reset_markers)
        for button in (
            self.add_button,
            self.edit_button,
            self.delete_button,
            self.reset_button,
        ):
            buttons.addWidget(button, 1)
        layout.addLayout(buttons)

        self.form = QFrame()
        self.form.setObjectName("tarkovMarkerForm")
        form_layout = QFormLayout(self.form)
        form_layout.setContentsMargins(10, 10, 10, 10)
        form_layout.setHorizontalSpacing(8)
        form_layout.setVerticalSpacing(6)
        form_layout.setLabelAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        form_layout.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )

        self.label_edit = QLineEdit()
        self.label_edit.setAccessibleName("标记名称")
        self.label_edit.setPlaceholderText("标记名称")
        form_layout.addRow("名称", self.label_edit)

        self.layer_combo = QComboBox()
        self.layer_combo.setAccessibleName("标记图层")
        for key, label, _ in MARKER_LAYERS:
            self.layer_combo.addItem(label, key)
        self.layer_combo.currentIndexChanged.connect(self._on_layer_changed)
        form_layout.addRow("图层", self.layer_combo)

        self.kind_combo = QComboBox()
        self.kind_combo.setAccessibleName("标记类型")
        form_layout.addRow("类型", self.kind_combo)

        self.floor_combo = QComboBox()
        self.floor_combo.setAccessibleName("标记楼层")
        for entry in INTERCHANGE_MAPS:
            self.floor_combo.addItem(entry.label, entry.key)
        self.floor_combo.currentIndexChanged.connect(self._on_floor_changed)
        form_layout.addRow("楼层", self.floor_combo)

        coords = QWidget()
        coords_layout = QHBoxLayout(coords)
        coords_layout.setContentsMargins(0, 0, 0, 0)
        coords_layout.setSpacing(6)
        self.x_spin = QDoubleSpinBox()
        self.x_spin.setAccessibleName("标记 X 坐标")
        self.x_spin.setDecimals(1)
        self.x_spin.setSingleStep(1.0)
        self.x_spin.setRange(0.0, 99999.0)
        self.y_spin = QDoubleSpinBox()
        self.y_spin.setAccessibleName("标记 Y 坐标")
        self.y_spin.setDecimals(1)
        self.y_spin.setSingleStep(1.0)
        self.y_spin.setRange(0.0, 99999.0)
        coords_layout.addWidget(self.x_spin, 1)
        coords_layout.addWidget(self.y_spin, 1)
        form_layout.addRow("坐标", coords)

        self.error_label = QLabel("")
        self.error_label.setObjectName("tarkovMarkerError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        form_layout.addRow(self.error_label)

        form_buttons = QHBoxLayout()
        form_buttons.setContentsMargins(0, 0, 0, 0)
        form_buttons.setSpacing(6)
        self.cancel_button = self._make_button("取消", "取消编辑标记", "关闭标记编辑表单")
        self.cancel_button.clicked.connect(self.close_form)
        self.save_button = QPushButton("保存")
        self.save_button.setObjectName("tarkovMarkerSaveButton")
        self.save_button.setAccessibleName("保存标记")
        self.save_button.setToolTip("保存标记")
        self.save_button.setFixedHeight(28)
        self.save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.save_button.clicked.connect(self._save)
        form_buttons.addWidget(self.cancel_button, 1)
        form_buttons.addWidget(self.save_button, 1)
        form_layout.addRow(form_buttons)

        self.form.hide()
        layout.addWidget(self.form)
        self._populate_kinds(self.layer_combo.currentData())
        self.refresh()

    def _make_button(self, text: str, accessible: str, tooltip: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("tarkovMarkerButton")
        button.setAccessibleName(accessible)
        button.setToolTip(tooltip)
        button.setFixedHeight(28)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return button

    def selected_marker_id(self) -> str | None:
        item = self.tree.currentItem()
        if item is None:
            selected = self.tree.selectedItems()
            item = selected[0] if selected else None
        if item is None:
            return None
        marker_id = item.data(0, Qt.ItemDataRole.UserRole)
        return str(marker_id) if marker_id else None

    def refresh(self, select_id: str | None = None) -> None:
        if select_id is None:
            select_id = self.selected_marker_id()
        self.tree.blockSignals(True)
        self.tree.clear()
        selected_item = None
        for marker in self.map_view.markers_for_floor():
            color = MARKER_COLORS.get(marker.kind, "#9aa3ad")
            shape = "diamond" if marker.layer == "transits" else "square"
            item = QTreeWidgetItem([marker.label, kind_label(marker.kind)])
            item.setIcon(0, shape_icon(color, shape))
            item.setData(0, Qt.ItemDataRole.UserRole, marker.id)
            tooltip = f"{layer_label(marker.layer)} · {kind_label(marker.kind)}"
            item.setToolTip(0, tooltip)
            item.setToolTip(1, tooltip)
            self.tree.addTopLevelItem(item)
            if marker.id == select_id:
                selected_item = item
        if selected_item is not None:
            self.tree.setCurrentItem(selected_item)
            selected_item.setSelected(True)
        self.tree.blockSignals(False)
        self._update_actions()

    def _update_actions(self) -> None:
        has_selection = self.selected_marker_id() is not None
        self.edit_button.setEnabled(has_selection)
        self.delete_button.setEnabled(has_selection)

    def _on_item_double_clicked(self, _item: QTreeWidgetItem, _column: int) -> None:
        self.start_edit()

    def _on_layer_changed(self, _index: int) -> None:
        self._populate_kinds(self.layer_combo.currentData())

    def _on_floor_changed(self, _index: int) -> None:
        self._apply_floor_limits(self.floor_combo.currentData())

    def _populate_kinds(self, layer: str, preferred: str | None = None) -> None:
        self.kind_combo.blockSignals(True)
        self.kind_combo.clear()
        for kind in KINDS_BY_LAYER.get(layer, ()):
            self.kind_combo.addItem(kind_label(kind), kind)
        if preferred is not None:
            index = self.kind_combo.findData(preferred)
            if index >= 0:
                self.kind_combo.setCurrentIndex(index)
        self.kind_combo.blockSignals(False)

    def _apply_floor_limits(self, floor_key: str | None) -> None:
        size = self.map_view.floor_size(floor_key) if floor_key else None
        max_x = size[0] if size is not None else 99999.0
        max_y = size[1] if size is not None else 99999.0
        self.x_spin.setRange(0.0, max_x)
        self.y_spin.setRange(0.0, max_y)

    def start_add(self) -> None:
        floor_key = self.map_view.current_floor
        size = self.map_view.floor_size(floor_key)
        x = size[0] / 2 if size is not None else 0.0
        y = size[1] / 2 if size is not None else 0.0
        self._open_form(
            None,
            "",
            "extracts",
            DEFAULT_KIND_BY_LAYER["extracts"],
            floor_key,
            x,
            y,
        )
        self.label_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def start_edit(self) -> None:
        marker_id = self.selected_marker_id()
        if marker_id is None:
            return
        marker = self.map_view.find_marker(marker_id)
        floor_key = self.map_view.marker_floor(marker_id)
        if marker is None or floor_key is None:
            return
        self._open_form(
            marker_id,
            marker.label,
            marker.layer,
            marker.kind,
            floor_key,
            marker.x,
            marker.y,
        )
        self.label_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self.label_edit.selectAll()

    def _open_form(
        self,
        marker_id: str | None,
        label: str,
        layer: str,
        kind: str,
        floor_key: str,
        x: float,
        y: float,
    ) -> None:
        self._editing_id = marker_id
        self._clear_error()
        self.label_edit.setText(label)
        self.layer_combo.blockSignals(True)
        layer_index = self.layer_combo.findData(layer)
        self.layer_combo.setCurrentIndex(layer_index if layer_index >= 0 else 0)
        self.layer_combo.blockSignals(False)
        self._populate_kinds(self.layer_combo.currentData(), kind)
        self.floor_combo.blockSignals(True)
        floor_index = self.floor_combo.findData(floor_key)
        self.floor_combo.setCurrentIndex(floor_index if floor_index >= 0 else 0)
        self.floor_combo.blockSignals(False)
        self._apply_floor_limits(self.floor_combo.currentData())
        self.x_spin.setValue(x)
        self.y_spin.setValue(y)
        self.form.show()
        self._update_actions()

    def close_form(self) -> None:
        self._editing_id = None
        self._clear_error()
        self.form.hide()
        self._update_actions()

    def _save(self) -> None:
        label = self.label_edit.text().strip()
        if not label:
            self._show_error("请输入标记名称。")
            self.label_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        layer = self.layer_combo.currentData()
        kind = self.kind_combo.currentData()
        floor_key = self.floor_combo.currentData()
        x = self.x_spin.value()
        y = self.y_spin.value()
        if self._editing_id is None:
            marker = self.map_view.add_marker(layer, label, x, y, kind, floor_key)
            if marker is None:
                self._show_error("保存失败：该楼层已存在同名标记，或输入无效。")
                return
            marker_id = marker.id
        else:
            marker_id = self._editing_id
            updated = self.map_view.update_marker(
                marker_id,
                label=label,
                layer=layer,
                kind=kind,
                x=x,
                y=y,
                floor=floor_key,
            )
            if not updated:
                self._show_error("保存失败：该楼层已存在同名标记，或输入无效。")
                return
        self.close_form()
        if self.map_view.current_floor != floor_key:
            self.map_view.set_floor(floor_key)
        self.refresh(select_id=marker_id)

    def delete_selected(self) -> None:
        marker_id = self.selected_marker_id()
        if marker_id is None:
            return
        if self.map_view.remove_marker(marker_id):
            if self._editing_id == marker_id:
                self.close_form()
            self._clear_error()
            self.refresh()

    def reset_markers(self) -> None:
        self.close_form()
        self.map_view.reset_markers()
        self.refresh()

    def _show_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_label.show()

    def _clear_error(self) -> None:
        self.error_label.setText("")
        self.error_label.hide()


class TarkovShell(QWidget):
    """塔科夫模式的主界面外壳：左侧导航 + 右侧内容。"""

    section_changed = Signal(int)
    radar_toggled = Signal(bool)
    edit_overlay_requested = Signal()
    shortcut_requested = Signal(str, str)

    def __init__(self, marker_store=None, preferences=None, parent=None):
        super().__init__(parent)
        self.marker_store = marker_store
        self.preferences = preferences
        self.timeout_spin = None
        self.overlay_markers_check = None
        self.screenshot_dir_edit = None
        self.screenshot_dir_feedback = None
        self.overlay_hotkey_edit = None
        self.overlay_hotkey_feedback = None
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
        self.edit_overlay_button = None
        self.calibrate_button = None
        self.cancel_calibration_button = None
        self.side_buttons_layout = None
        self.legend_card = None
        self.marker_card = None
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
        if preferences is not None:
            preferences.module_option_changed.connect(self._sync_shortcut)
            preferences.module_option_changed.connect(self._sync_screenshot_dir)
        self.set_current_index(0)

    def _build_page(self, item: TarkovSection) -> QWidget:
        if item.key == "map":
            return self._build_gallery_page(item)
        if item.key == "settings":
            return self._build_settings_page(item)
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
        self.minimap_button.setToolTip("开启小地图悬浮窗")
        self.minimap_button.setCheckable(True)
        self.minimap_button.setFixedHeight(32)
        self.minimap_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.minimap_button.clicked.connect(self._on_minimap_clicked)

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

        self.edit_overlay_button = QPushButton("调整悬浮窗")
        self.edit_overlay_button.setObjectName("tarkovSideButton")
        self.edit_overlay_button.setAccessibleName("调整悬浮窗")
        self.edit_overlay_button.setToolTip("调整小地图悬浮窗的位置与大小")
        self.edit_overlay_button.setFixedHeight(32)
        self.edit_overlay_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_overlay_button.setEnabled(False)
        self.edit_overlay_button.clicked.connect(self.edit_overlay_requested.emit)
        side_layout.addWidget(self.edit_overlay_button)

        self.overlay_mode_combo = QComboBox()
        self.overlay_mode_combo.setAccessibleName("小地图模式")
        self.overlay_mode_combo.setToolTip("切换小地图显示范围")
        self.overlay_mode_combo.addItem("局部", "local")
        self.overlay_mode_combo.addItem("全图", "overview")
        self.overlay_mode_combo.setMinimumHeight(32)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("小地图模式"))
        mode_row.addWidget(self.overlay_mode_combo, 1)
        side_layout.addLayout(mode_row)

        self.legend_card = LegendCard()
        self.legend_card.layer_toggled.connect(self.map_canvas.set_layer_visible)
        side_layout.addWidget(self.legend_card, 0)

        self.marker_card = MarkerCard(self.map_canvas)
        side_layout.addWidget(self.marker_card, 1)
        self.map_canvas.markers_changed.connect(self._refresh_marker_ui)
        self.map_canvas.floor_changed.connect(self._on_floor_changed)
        self.map_canvas.calibration_changed.connect(self._on_calibration_changed)
        self._refresh_marker_ui()
        layout.addWidget(side, 3)
        return view

    def _build_settings_page(self, item: TarkovSection) -> QWidget:
        page = QWidget()
        page.setObjectName("tarkovPage")
        page.setAccessibleName(f"{item.title}页面")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(28, 24, 28, 24)
        outer.setSpacing(8)
        title = QLabel(item.title)
        title.setObjectName("tarkovPageTitle")
        description = QLabel(item.description)
        description.setObjectName("tarkovPageDescription")
        description.setWordWrap(True)
        outer.addWidget(title)
        outer.addWidget(description)
        outer.addSpacing(8)

        scroll = QScrollArea()
        scroll.setObjectName("tarkovSettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("tarkovSettingsBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)
        preferences = self.preferences

        monitor_card = QFrame()
        monitor_card.setObjectName("tarkovSettingsCard")
        form = QFormLayout(monitor_card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        timeout_caption = QLabel("位置过期时间")
        timeout_caption.setObjectName("groupLabel")
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setObjectName("tarkovSettingSpin")
        self.timeout_spin.setAccessibleName("位置过期时间")
        self.timeout_spin.setRange(10, 86400)
        self.timeout_spin.setSingleStep(30)
        self.timeout_spin.setSuffix(" 秒")
        timeout = 300
        if preferences is not None:
            try:
                timeout = int(preferences.module_option("tarkov", "position_timeout_s"))
            except Exception:
                timeout = 300
        self.timeout_spin.setValue(max(10, min(86400, timeout)))
        self.timeout_spin.valueChanged.connect(self._save_position_timeout)
        timeout_caption.setBuddy(self.timeout_spin)
        form.addRow(timeout_caption, self.timeout_spin)

        self.overlay_markers_check = QCheckBox("在悬浮层显示地图标记")
        self.overlay_markers_check.setAccessibleName("在悬浮层显示地图标记")
        show_markers = True
        if preferences is not None:
            try:
                show_markers = bool(preferences.tarkov_overlay().get("show_markers", True))
            except Exception:
                show_markers = True
        self.overlay_markers_check.setChecked(show_markers)
        self.overlay_markers_check.toggled.connect(self._save_show_markers)
        markers_caption = QLabel("地图标记")
        markers_caption.setObjectName("groupLabel")
        form.addRow(markers_caption, self.overlay_markers_check)
        layout.addWidget(monitor_card)

        directory_card = QFrame()
        directory_card.setObjectName("tarkovSettingsCard")
        directory_layout = QVBoxLayout(directory_card)
        directory_layout.setContentsMargins(16, 14, 16, 14)
        directory_layout.setSpacing(8)
        directory_caption = QLabel("截图目录覆盖")
        directory_caption.setObjectName("groupLabel")
        directory_layout.addWidget(directory_caption)
        directory_row = QHBoxLayout()
        directory_row.setSpacing(8)
        self.screenshot_dir_edit = QLineEdit()
        self.screenshot_dir_edit.setAccessibleName("截图目录覆盖")
        self.screenshot_dir_edit.setMaxLength(512)
        self.screenshot_dir_edit.setPlaceholderText("留空 = 自动使用默认截图目录")
        override = ""
        if preferences is not None:
            try:
                override = str(preferences.module_option("tarkov", "screenshot_dir") or "")
            except Exception:
                override = ""
        self.screenshot_dir_edit.setText(override)
        self.screenshot_dir_edit.editingFinished.connect(self._save_screenshot_dir)
        directory_row.addWidget(self.screenshot_dir_edit, 1)
        choose = QPushButton("选择目录…")
        choose.setObjectName("tarkovMarkerButton")
        choose.clicked.connect(self._choose_screenshot_dir)
        directory_row.addWidget(choose)
        reset = QPushButton("恢复自动")
        reset.setObjectName("tarkovMarkerButton")
        reset.clicked.connect(self._reset_screenshot_dir)
        directory_row.addWidget(reset)
        directory_layout.addLayout(directory_row)
        directory_hint = QLabel(
            "只监听该目录中新增的 PNG 文件名与文件时间，不打开或识别图片内容；"
            "已有文件只记基线，不回放。"
        )
        directory_hint.setObjectName("tarkovSettingsHint")
        directory_hint.setWordWrap(True)
        directory_layout.addWidget(directory_hint)
        self.screenshot_dir_feedback = QLabel()
        self.screenshot_dir_feedback.setObjectName("status")
        self.screenshot_dir_feedback.setWordWrap(True)
        directory_layout.addWidget(self.screenshot_dir_feedback)
        layout.addWidget(directory_card)
        self._refresh_screenshot_dir_feedback()

        shortcut_card = QFrame()
        shortcut_card.setObjectName("tarkovSettingsCard")
        shortcut_layout = QVBoxLayout(shortcut_card)
        shortcut_layout.setContentsMargins(16, 14, 16, 14)
        shortcut_layout.setSpacing(8)
        shortcut_caption = QLabel("快捷键")
        shortcut_caption.setObjectName("groupLabel")
        shortcut_layout.addWidget(shortcut_caption)
        shortcut_hint = QLabel(
            "选中塔科夫板块后，在《逃离塔科夫》或渡鸦位于前台时生效。"
            "打开小地图后，可隐藏或显示悬浮层、切换视图或进入调整模式。"
        )
        shortcut_hint.setObjectName("tarkovSettingsHint")
        shortcut_hint.setWordWrap(True)
        shortcut_layout.addWidget(shortcut_hint)
        self.shortcut_editors = {}
        self.shortcut_feedback = {}
        captions = {
            "overlay_hotkey": "显示或隐藏小地图悬浮层",
            "radar_toggle_hotkey": "打开或关闭小地图和截图监听",
            "radar_mode_hotkey": "切换全图和局部",
            "radar_edit_hotkey": "调整小地图",
        }
        for key, caption in captions.items():
            label = preferences.module_option("tarkov", key) if preferences else TARKOV_SHORTCUTS[key]
            editor = ShortcutEdit(QKeySequence(label))
            editor.setAccessibleName(caption)
            editor.setMaximumSequenceLength(1)
            self.shortcut_editors[key] = editor
            shortcut_layout.addWidget(QLabel(caption))
            row = QHBoxLayout()
            row.addWidget(editor, 1)
            reset = QPushButton("恢复默认")
            reset.setObjectName("tarkovMarkerButton")
            reset.clicked.connect(lambda _, key=key: self._reset_shortcut(key))
            row.addWidget(reset)
            apply = QPushButton("应用")
            apply.setObjectName("tarkovMarkerButton")
            apply.clicked.connect(lambda _, key=key: self._apply_shortcut(key))
            row.addWidget(apply)
            shortcut_layout.addLayout(row)
            feedback = QLabel()
            feedback.setObjectName("status")
            feedback.setWordWrap(True)
            self.shortcut_feedback[key] = feedback
            shortcut_layout.addWidget(feedback)
        layout.addWidget(shortcut_card)

        note_card = QFrame()
        note_card.setObjectName("tarkovSettingsCard")
        note_layout = QVBoxLayout(note_card)
        note_layout.setContentsMargins(16, 14, 16, 14)
        note_layout.setSpacing(6)
        note_caption = QLabel("非官方说明与实现边界")
        note_caption.setObjectName("groupLabel")
        note_layout.addWidget(note_caption)
        note = QLabel(
            "本功能为第三方非官方辅助参考，与 Battlestate Games 无关，不承诺实时性，"
            "也不承诺符合游戏服务条款或反作弊判定。\n"
            "程序只读取游戏截图目录中 PNG 的文件名与文件时间，不打开或识别图片内容，"
            "不读取游戏内存、不注入、不模拟按键、不自动截图、不做图像识别；"
            "位置是手动按游戏截图键时的快照。\n"
            "独占全屏下系统置顶窗口可能无法覆盖游戏画面，建议游戏使用无边框或窗口化全屏。"
        )
        note.setObjectName("tarkovSettingsHint")
        note.setWordWrap(True)
        note_layout.addWidget(note)
        layout.addWidget(note_card)
        layout.addStretch(1)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        return page

    def _save_position_timeout(self, value: int) -> None:
        if self.preferences is None:
            return
        if not self.preferences.set_module_option("tarkov", "position_timeout_s", int(value)):
            if self.timeout_spin is not None:
                with QSignalBlocker(self.timeout_spin):
                    self.timeout_spin.setValue(
                        int(self.preferences.module_option("tarkov", "position_timeout_s"))
                    )

    def _save_show_markers(self, checked: bool) -> None:
        if self.preferences is None:
            return
        if not self.preferences.set_tarkov_overlay(show_markers=bool(checked)):
            if self.overlay_markers_check is not None:
                with QSignalBlocker(self.overlay_markers_check):
                    self.overlay_markers_check.setChecked(
                        bool(self.preferences.tarkov_overlay().get("show_markers", True))
                    )

    def _save_screenshot_dir(self) -> None:
        if self.preferences is None or self.screenshot_dir_edit is None:
            return
        folder = self.screenshot_dir_edit.text().strip()[:512]
        if not self.preferences.set_module_option("tarkov", "screenshot_dir", folder):
            with QSignalBlocker(self.screenshot_dir_edit):
                self.screenshot_dir_edit.setText(
                    str(self.preferences.module_option("tarkov", "screenshot_dir") or "")
                )
        self._refresh_screenshot_dir_feedback()

    def _choose_screenshot_dir(self) -> None:
        if self.screenshot_dir_edit is None:
            return
        current = self.screenshot_dir_edit.text().strip() or str(default_screenshot_directory())
        folder = QFileDialog.getExistingDirectory(self, "选择截图目录", current)
        if folder:
            self.screenshot_dir_edit.setText(folder)
            self._save_screenshot_dir()

    def _reset_screenshot_dir(self) -> None:
        if self.screenshot_dir_edit is None:
            return
        self.screenshot_dir_edit.setText("")
        self._save_screenshot_dir()

    def _refresh_screenshot_dir_feedback(self) -> None:
        if self.screenshot_dir_feedback is None or self.preferences is None:
            return
        try:
            override = str(self.preferences.module_option("tarkov", "screenshot_dir") or "").strip()
        except Exception:
            override = ""
        if override:
            self.screenshot_dir_feedback.setText(f"当前使用自定义目录：{override}")
        else:
            self.screenshot_dir_feedback.setText(
                f"当前使用默认目录：{default_screenshot_directory()}"
            )

    def _sync_screenshot_dir(self, module: str, key: str) -> None:
        if (module, key) == ("tarkov", "screenshot_dir") and self.screenshot_dir_edit is not None:
            self.screenshot_dir_edit.setText(self.preferences.module_option(module, key))
            self._refresh_screenshot_dir_feedback()

    def _apply_shortcut(self, key: str) -> None:
        label = self.shortcut_editors[key].keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        feedback = self.shortcut_feedback[key]
        try:
            codes = shortcut_codes(label)
        except ValueError:
            feedback.setText("组合无效，请重新录入。")
            return
        if self.preferences is not None and shortcut_conflicts(
            self.preferences.modules["tarkov"], key, codes, TARKOV_SHORTCUTS
        ):
            feedback.setText("与塔科夫板块的另一个快捷键重复，请换一个组合。")
            return
        self.shortcut_requested.emit(key, label)

    def _reset_shortcut(self, key: str) -> None:
        self.shortcut_editors[key].setKeySequence(QKeySequence(TARKOV_SHORTCUTS[key]))
        self._apply_shortcut(key)

    def _sync_shortcut(self, module: str, key: str) -> None:
        if module == "tarkov" and key in self.shortcut_editors:
            self.shortcut_editors[key].setKeySequence(QKeySequence(self.preferences.module_option(module, key)))

    def _on_minimap_clicked(self, checked: bool) -> None:
        self._sync_radar_button(checked)
        self.radar_toggled.emit(checked)

    def _sync_radar_button(self, enabled: bool) -> None:
        if self.minimap_button is None:
            return
        if self.minimap_button.isChecked() != enabled:
            self.minimap_button.setChecked(enabled)
        text = "关闭小地图" if enabled else "小地图"
        tip = "关闭小地图并停止监听截图目录" if enabled else "开启小地图悬浮窗"
        self.minimap_button.setText(text)
        self.minimap_button.setAccessibleName(text)
        self.minimap_button.setToolTip(tip)
        if self.edit_overlay_button is not None:
            self.edit_overlay_button.setEnabled(enabled)

    def set_radar_enabled(self, enabled: bool) -> None:
        """同步“小地图”开关与“调整悬浮窗”按钮状态（不触发信号）。"""
        self._sync_radar_button(enabled)

    def _refresh_marker_ui(self) -> None:
        if self.marker_card is not None:
            self.marker_card.refresh()
        if self.legend_card is not None and self.map_canvas is not None:
            self.legend_card.set_counts(self.map_canvas.marker_counts())

    def _on_floor_changed(self, _floor_key: str) -> None:
        if self.marker_card is not None:
            self.marker_card.close_form()
        self._refresh_marker_ui()

    def _on_calibration_changed(self, active: bool) -> None:
        self._sync_calibration_ui(active)
        if self.marker_card is not None:
            if active:
                self.marker_card.close_form()
            self.marker_card.setEnabled(not active)
        self._refresh_marker_ui()

    def _open_gallery_item(self, index: int) -> None:
        if not 0 <= index < len(GALLERY_ITEMS):
            return
        # 占位卡片（无英文名 alt）尚未接入地图，点击只展开画廊，不进入互动地图详情。
        if not GALLERY_ITEMS[index].alt:
            return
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
