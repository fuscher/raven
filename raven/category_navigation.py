"""In-place category browser for the library sidebar."""

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import (
    QAbstractButton, QFrame, QGraphicsOpacityEffect, QLayout, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .catalog_view import font
from .library import CATEGORY_TREE
from .theme import PALETTES, glyph


ALL = "全部分类"
ICONS = {"武器": "diamond", "装备": "item", "目标": "boss", "特质": "trait", "基础机制": "book"}
ROW_HEIGHT = 32


def animate(owner, duration, callback):
    motion = QVariantAnimation(owner)
    motion.setDuration(duration)
    motion.setEasingCurve(QEasingCurve.Type.OutCubic)
    motion.valueChanged.connect(callback)
    return motion


def retarget(motion, start, end):
    motion.stop()
    motion.setStartValue(float(start))
    motion.setEndValue(float(end))
    motion.start()


class CategoryRow(QAbstractButton):
    """A real button for keyboard focus and accessibility, with a painted branch."""

    def __init__(self, tree, name, count, group=None):
        super().__init__()
        self.tree = tree
        self.group = group
        self.count = str(count)
        self.setText(name)
        self.setAccessibleName(f"{name}，{count} 条")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(ROW_HEIGHT if group else 38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.clicked.connect(lambda: tree.activate(self))

    def enterEvent(self, event):
        self.tree.point_to(self)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self.tree.hover is self:
            self.tree.point_to(None)
        super().leaveEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.tree.focused = self
        self.tree.point_to(None)
        self.tree.ensureWidgetVisible(self, 0, 4)

    def keyPressEvent(self, event):
        if not self.tree.navigate(self, event.key()):
            super().keyPressEvent(event)

    def paintEvent(self, event):
        colors = self.tree.colors
        name = self.text()
        selected = name == self.tree.selected
        active = self.tree.parents.get(self.tree.selected) == name
        hot = (self.tree.hover or self.tree.focused) is self
        ink = colors.accent if selected or active or hot else colors.text
        w, h = self.width(), self.height()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.group:
                self.group.paint_branch(painter, self)
            left = 38 if self.group else 2
            if selected or hot:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(colors.selected if selected else colors.hover))
                painter.drawRoundedRect(QRectF(left, 1, w - left, h - 2), 5, 5)
            if not self.group:
                color = ink if selected or active or hot else colors.muted
                glyph(ICONS.get(name, "layers"), color).paint(painter, 11, 11, 16, 16)
            painter.setFont(font(13 if self.group else 14, not self.group or selected))
            painter.setPen(QColor(ink))
            x = (48 if self.group else 38) + (2 if hot else 0)
            painter.drawText(QRectF(x, 0, w - x - 54, h), Qt.AlignVCenter, name)
            painter.setFont(font(12))
            painter.setPen(QColor(colors.accent if selected else colors.muted))
            painter.drawText(QRectF(w - 60, 0, 32, h), Qt.AlignVCenter | Qt.AlignRight, self.count)
            if selected:
                glyph("check", colors.accent).paint(painter, w - 21, h // 2 - 7, 14, 14)
            elif name in self.tree.groups:
                painter.translate(w - 14, h / 2)
                painter.rotate(90 * self.tree.groups[name].fraction)
                glyph("chevron", ink).paint(painter, -7, -7, 14, 14)


class Branch(QWidget):
    """Animate a clipped strip of fixed-height children without resizing their text."""

    def __init__(self, tree, header, children):
        super().__init__()
        self.header = header
        self.rows = [tree.add_row(label, keys, self) for label, keys in children]
        self.fraction = 0.
        self.fold = animate(self, 240, self.reveal)
        self.fold.finished.connect(tree.ensure_focus)
        self.setFixedHeight(0)
        self.setEnabled(False)
        for row in self.rows:
            row.setParent(self)

    def resizeEvent(self, event):
        for i, row in enumerate(self.rows):
            row.setGeometry(0, i * ROW_HEIGHT, self.width(), ROW_HEIGHT)

    def reveal(self, fraction):
        self.fraction = fraction
        self.setFixedHeight(round(len(self.rows) * ROW_HEIGHT * fraction))
        self.header.update()

    def expand(self, expanded):
        self.setEnabled(expanded)
        self.header.setChecked(expanded)
        retarget(self.fold, self.fraction, expanded)

    def paint_branch(self, painter, row):
        tree = row.tree
        target = tree.hover or tree.focused
        if not target or target.group is not self:
            target = tree.buttons[tree.selected]
        painter.save()
        painter.setBrush(Qt.NoBrush)
        path = QPainterPath(QPointF(19, 0))
        path.lineTo(19, 8)
        path.quadTo(19, 16, 27, 16)
        path.lineTo(34, 16)
        painter.setPen(QPen(QColor(tree.colors.line_strong), 1.3))
        if row is not self.rows[-1]:
            painter.drawLine(19, 0, 19, ROW_HEIGHT)
        painter.drawPath(path)
        if target.group is self:
            length = (target.y() + path.length()) * tree.travel - row.y()
            if length > 0:
                pen = QPen(QColor(tree.colors.accent), 1.7)
                pen.setDashPattern([length / 1.7, 500])
                painter.setPen(pen)
                if row is target:
                    painter.drawPath(path)
                elif row.y() < target.y():
                    painter.drawLine(19, 0, 19, ROW_HEIGHT)
        painter.restore()


class CategoryTree(QScrollArea):
    chosen = Signal(str)

    def __init__(self, cards, parent):
        super().__init__(parent)
        self.colors = PALETTES["copper"]
        self.selected = ALL
        self.hover = self.focused = self.expanded = None
        self.travel = 1.
        self.line = animate(self, 260, self.draw_line)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet("QWidget { background: transparent; }")
        content = QWidget()
        self.column = QVBoxLayout(content)
        self.column.setSizeConstraint(QLayout.SetMinAndMaxSize)
        self.column.setContentsMargins(0, 0, 4, 0)
        self.column.setSpacing(0)
        self.setWidget(content)
        self.buttons = {}
        self.groups = {}
        self.parents = {}
        self.filters = {ALL: None}
        self.sections = [set(card.filter_sections) for card in cards]
        self.column.addWidget(self.add_row(ALL, None))
        self.column.addSpacing(4)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        self.column.addWidget(rule)
        self.column.addSpacing(3)
        for name, children in CATEGORY_TREE:
            keys = tuple(key for _, values in children for key in values) or (name,)
            header = self.add_row(name, keys)
            self.column.addWidget(header)
            if children:
                header.setCheckable(True)
                self.parents.update({label: name for label, _ in children})
                branch = Branch(self, header, children)
                self.groups[name] = branch
                self.column.addWidget(branch)
        self.column.addStretch()

    def add_row(self, name, keys, group=None):
        count = sum(1 for sections in self.sections if not keys or sections.intersection(keys))
        row = CategoryRow(self, name, count, group)
        self.buttons[name] = row
        self.filters[name] = keys
        return row

    def draw_line(self, fraction):
        self.travel = fraction
        self.widget().update()

    def point_to(self, row):
        self.hover = row
        target = row or self.focused
        if target and target.group:
            retarget(self.line, 0, 1)
        self.widget().update()

    def ensure_focus(self):
        if self.focused:
            self.ensureWidgetVisible(self.focused, 0, 4)

    def expand(self, name):
        if self.expanded == name:
            return
        if self.expanded:
            self.groups[self.expanded].expand(False)
        self.expanded = name
        if name:
            self.groups[name].expand(True)

    def open_selection(self):
        self.hover = None
        for branch in self.groups.values():
            branch.fold.stop()
            branch.setEnabled(False)
            branch.header.setChecked(False)
            branch.reveal(0.)
        self.expanded = None
        self.expand(self.parents.get(self.selected))
        self.buttons[self.selected].setFocus()
        self.ensure_focus()

    def activate(self, row):
        name = row.text()
        if name in self.groups:
            row.setFocus()
            self.expand(None if name == self.expanded else name)
        else:
            self.chosen.emit(name)

    def navigate(self, row, key):
        name = row.text()
        if key in (Qt.Key_Up, Qt.Key_Down):
            rows = [button for button in self.buttons.values() if button.isEnabled()]
            step = 1 if key == Qt.Key_Down else -1
            rows[(rows.index(row) + step) % len(rows)].setFocus()
        elif key == Qt.Key_Left:
            if row.group:
                row.group.header.setFocus()
            elif name == self.expanded:
                self.expand(None)
        elif key == Qt.Key_Right and name in self.groups:
            self.expand(name)
            self.groups[name].rows[0].setFocus()
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            self.activate(row)
        else:
            return False
        return True


class CategoryNavigation(QFrame):
    """Keep the content pane anchored while swapping the two navigation views."""

    changed = Signal()

    def __init__(self, cards, listing, entries):
        super().__init__()
        self.setObjectName("index")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 8, 4, 6)
        layout.setSpacing(6)
        self.toggle = QPushButton()
        self.toggle.setObjectName("categorySwitch")
        self.toggle.setFixedHeight(36)
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.clicked.connect(self.switch)
        layout.addWidget(self.toggle)
        self.stage = QWidget()
        self.stage.setObjectName("navigationStage")
        layout.addWidget(self.stage, 1)
        self.entries = entries
        self.listing = listing
        self.listing.setParent(self.stage)
        self.tree = CategoryTree(cards, self.stage)
        self.tree.chosen.connect(self.choose)
        self.tree.hide()
        self.index_fade = QGraphicsOpacityEffect(listing)
        self.tree_fade = QGraphicsOpacityEffect(self.tree)
        listing.setGraphicsEffect(self.index_fade)
        self.tree.setGraphicsEffect(self.tree_fade)
        self.opened = False
        self.progress = 0.
        self.slide = animate(self, 230, self.position_pages)
        self.slide.finished.connect(self.finish)
        self.stage.installEventFilter(self)
        self.position_pages(0.)

    def text(self):
        return self.tree.selected

    @property
    def selected_label(self):
        return "" if self.tree.selected == ALL else self.tree.selected

    @property
    def selected_sections(self):
        return self.tree.filters[self.tree.selected]

    def set_theme(self, palette):
        self.tree.colors = palette
        self.tree.widget().update()
        self.sync_button()

    def sync_button(self):
        accent = self.tree.colors.accent
        title = self.tree.selected
        parent = self.tree.parents.get(title)
        if self.opened:
            icon = glyph("chevron", accent).pixmap(16, 16)
            self.toggle.setIcon(QIcon(icon.transformed(QTransform().rotate(180))))
            self.toggle.setText("返回资料索引")
        else:
            self.toggle.setIcon(glyph("layers", accent))
            self.toggle.setText(f"{parent}  /  {title}" if parent else title)
        self.toggle.setToolTip("返回资料索引 (Esc)" if self.opened else "选择资料分类")

    def set_category(self, label):
        if label and (label not in self.tree.filters or label in self.tree.groups):
            raise ValueError(f"未知分类：{label}")
        target = label if label and label != self.selected_label else ALL
        if self.tree.selected != target:
            self.tree.selected = target
            self.sync_button()
            self.changed.emit()

    def clear(self):
        self.set_category(None)

    def choose(self, label):
        if self.opened:
            if label != self.tree.selected:
                self.set_category(label)
            self.switch()

    def eventFilter(self, watched, event):
        if watched is self.stage and event.type() == QEvent.Type.Resize:
            for page in (self.listing, self.tree):
                page.resize(event.size())
            self.position_pages(self.progress)
        return super().eventFilter(watched, event)

    def position_pages(self, progress):
        self.progress = progress
        self.listing.move(round(15 * progress), 0)
        self.tree.move(round(-15 * (1 - progress)), 0)
        self.index_fade.setOpacity(max(0., 1 - progress * 1.45))
        self.tree_fade.setOpacity(max(0., (progress - .28) / .72))

    def switch(self, *, focus=True):
        self.opened = not self.opened
        self.sync_button()
        incoming, outgoing = (self.tree, self.listing) if self.opened else (self.listing, self.tree)
        incoming.setEnabled(True)
        incoming.show()
        incoming.raise_()
        if self.opened:
            self.tree.open_selection()
        elif focus:
            self.entries.setFocus()
        outgoing.setEnabled(False)
        retarget(self.slide, self.progress, float(self.opened))

    def finish(self):
        (self.listing if self.opened else self.tree).hide()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.opened:
            self.switch()
        else:
            super().keyPressEvent(event)
