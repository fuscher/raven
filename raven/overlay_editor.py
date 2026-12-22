"""Editing controls for the Hunt map. All positions are local to the overlay."""

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QSizeGrip, QToolButton

from .theme import PALETTES, active_palette, glyph


class EditorGrip(QSizeGrip):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(22, 22)
        self.setToolTip("拖动调整覆盖范围")
        self.setAccessibleName("调整覆盖范围")

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(12, 17, 23, 215))
            painter.drawRoundedRect(self.rect(), 4, 4)
            painter.setPen(QPen(self.parentWidget().controls.edge, 2))
            for d in (5, 10, 15):
                painter.drawLine(d, 18, 18, d)


class OverlayToolbar(QFrame):
    def __init__(self, overlay):
        super().__init__(overlay)
        self.setObjectName("huntEditBar")
        self.setAccessibleName("悬浮层编辑工具")
        self.setAttribute(Qt.WA_NoMousePropagation)
        self.shortcut = None
        self.position = None
        self.drag_start = None
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(4, 4, 4, 4)
        self.row.setSpacing(2)
        self.handle = QLabel()
        self.handle.setFixedSize(22, 30)
        self.handle.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("拖动工具栏")
        self.row.addWidget(self.handle)
        self.buttons = {}
        self.minus = self.button("minus", "缩小图注", lambda: overlay.zoom_by_step(-1))
        self.percent = self.button("", "恢复 100% 缩放，保留窗口位置和尺寸", lambda: overlay.zoom_to(1.0))
        self.percent.setFixedWidth(52)
        self.plus = self.button("plus", "放大图注", lambda: overlay.zoom_by_step(1))
        self.rule = QFrame()
        self.rule.setObjectName("editRule")
        self.rule.setFixedSize(1, 18)
        self.row.addWidget(self.rule)
        self.reset = self.button("reset", "复位窗口位置、尺寸和图注缩放", overlay.reset_layout)
        self.help_button = self.button("question", "操作帮助", self.show_help)
        self.hide_button = self.button("eye-off", "隐藏悬浮层", overlay.hide)
        self.more = self.button("more", "更多操作", self.show_more)
        self.lock_button = self.button("lock", "锁定悬浮层，恢复鼠标穿透", overlay.lock)
        self.lock_button.setObjectName("lockOverlay")
        self.lock_button.setText("锁定")
        self.more_menu = QMenu(self)
        self.zoom_actions = [
            self.more_menu.addAction("放大图注", self.plus.click),
            self.more_menu.addAction("恢复 100% 缩放", self.percent.click),
            self.more_menu.addAction("缩小图注", self.minus.click),
            self.more_menu.addSeparator(),
        ]
        self.more_menu.addAction("完整复位", self.reset.click)
        self.more_menu.addAction("操作帮助", self.show_help)
        self.more_menu.addSeparator()
        self.more_menu.addAction("隐藏悬浮层", overlay.hide)
        self.help_menu = QMenu(self)
        self.set_theme(active_palette())
        self.sync_zoom()

    def button(self, icon, label, callback):
        button = QToolButton()
        button.setFixedSize(30, 30)
        button.setIconSize(QSize(18, 18))
        button.setCursor(Qt.PointingHandCursor)
        button.setFocusPolicy(Qt.StrongFocus)
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.clicked.connect(callback)
        self.buttons[icon] = button
        self.row.addWidget(button)
        return button

    def set_theme(self, palette):
        # Even the light desktop theme needs a dark plate over bright game terrain.
        light = palette == PALETTES["atlas"]
        self.edge = QColor("#63d6bf" if light else palette.accent)
        bg = "#152321" if light else palette.panel
        self.setStyleSheet(f"""
            QFrame#huntEditBar {{ background: #eb{bg[1:]}; border: 1px solid #636c74;
                border-radius: {palette.radius}px; }}
            QFrame#editRule {{ background: #636c74; border: none; }}
            QToolButton {{ background: transparent; color: #f4f6f8; padding: 0;
                border: 1px solid transparent; border-radius: {palette.radius_sm}px; font-size: 13px; }}
            QToolButton:hover {{ background: rgba(255,255,255,32); }}
            QToolButton:pressed {{ background: rgba(255,255,255,55); }}
            QToolButton:focus {{ border-color: {self.edge.name()}; }}
            QToolButton#lockOverlay {{ background: {palette.accent}; color: {palette.ink}; font-weight: bold; }}
            QToolButton#lockOverlay:hover, QToolButton#lockOverlay:focus {{ border-color: white; }}
            QMenu {{ background: {bg}; color: #f4f6f8; border: 1px solid #636c74; padding: 5px; }}
            QMenu::item {{ padding: 6px 14px; }}
            QMenu::item:disabled {{ color: #ecf0f4; }}
            QMenu::item:selected {{ background: {palette.accent}; color: {palette.ink}; }}
            QMenu::separator {{ background: #636c74; height: 1px; margin: 4px; }}
        """)
        self.handle.setPixmap(glyph("grip", "#c1c8d0").pixmap(18, 18))
        for name, button in self.buttons.items():
            if name:
                button.setIcon(glyph(name, palette.ink if name == "lock" else "#f4f6f8"))
        self.arrange()

    def sync_zoom(self):
        factor = self.parentWidget().zoom_factor
        self.percent.setText(f"{factor:.0%}")
        self.percent.setAccessibleName(f"当前缩放 {factor:.0%}，点击恢复 100%")
        self.minus.setEnabled(factor > 0.25)
        self.plus.setEnabled(factor < 8.0)

    def arrange(self):
        width = self.parentWidget().width()
        zoom = [self.minus, self.percent, self.plus]
        full = [self.handle, *zoom, self.rule, self.reset, self.help_button, self.hide_button]
        compact = [*zoom, self.more]
        lock_width = self.lock_button.fontMetrics().horizontalAdvance("锁定") + 40
        margins = self.row.contentsMargins()
        padding = margins.left() + margins.right() + 2 * self.frameWidth()

        def required(widgets, lock):
            return padding + sum(w.width() for w in widgets) + self.row.spacing() * len(widgets) + lock

        if required(full, lock_width) <= width - 8:
            visible = full
        elif required(compact, 30) <= width - 8:
            visible = compact
        else:
            visible = [self.more]
        expanded = visible is full
        self.lock_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if expanded else Qt.ToolButtonIconOnly)
        self.lock_button.setFixedWidth(lock_width if expanded else 30)
        for widget in [*full, self.more]:
            widget.setVisible(widget in visible)
        self.setFixedSize(required(visible, self.lock_button.width()), padding + 30)
        self.reposition()

    def reposition(self):
        parent = self.parentWidget()
        dx = parent.width() - self.width()
        dy = parent.height() - self.height() - 24
        if self.position is None:
            self.move(dx // 2, min(10, dy))
        else:
            self.move(round(dx * self.position.x()), round(dy * self.position.y()))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_start = event.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag_start is None:
            return
        parent = self.parentWidget()
        pos = parent.mapFromGlobal(event.globalPosition().toPoint()) - self.drag_start
        dx = max(1, parent.width() - self.width())
        dy = max(1, parent.height() - self.height() - 24)
        self.position = QPointF(min(1, max(0, pos.x() / dx)), min(1, max(0, pos.y() / dy)))
        self.reposition()

    def mouseReleaseEvent(self, event):
        self.drag_start = None
        self.setCursor(Qt.OpenHandCursor)

    def menu_contains(self, global_pos):
        return any(menu.isVisible() and menu.geometry().contains(global_pos)
                   for menu in (self.more_menu, self.help_menu))

    def show_more(self):
        narrow = self.percent.isHidden()
        for action in self.zoom_actions:
            action.setVisible(narrow)
        self.zoom_actions[0].setEnabled(self.plus.isEnabled())
        self.zoom_actions[1].setText(f"恢复 100% 缩放（当前 {self.percent.text()}）")
        self.zoom_actions[2].setEnabled(self.minus.isEnabled())
        self.more_menu.popup(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    def show_help(self):
        parent = self.parentWidget()
        owner = parent.owner() if parent.owner else None
        options = owner.preferences.options if owner else {}
        toggle = options.get("overlay_hotkey") if self.shortcut is None else self.shortcut
        menu = self.help_menu
        menu.clear()
        for label, value in (("移动悬浮层", "左键拖动"), ("移动图注", "右键拖动"),
                             ("缩放图注", "滚轮"), ("调整尺寸", "拖动右下角"),
                             ("移动工具栏", "拖动栏边或手柄")):
            menu.addAction(f"{label}\t{value}").setEnabled(False)
        menu.addSeparator()
        for label, value in (("显示 / 隐藏", toggle), ("编辑模式", options.get("overlay_edit_hotkey")),
                             ("添加标点", options.get("quick_mark_hotkey")),
                             ("移除标点", options.get("quick_mark_remove_hotkey")),
                             ("清空标点", options.get("quick_mark_clear_hotkey"))):
            menu.addAction(f"{label}\t{value or '快捷键不可用'}").setEnabled(False)
        button = self.more if self.help_button.isHidden() else self.help_button
        menu.popup(button.mapToGlobal(button.rect().bottomLeft()))

    def hideEvent(self, event):
        self.help_menu.close()
        self.more_menu.close()
        self.drag_start = None
        self.setCursor(Qt.OpenHandCursor)
        super().hideEvent(event)
