"""Frameless dialogs that reuse the main window's dark custom title-bar style."""

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .theme import active_palette, glyph, raven_mark, window_radius
from .titlebar import CaptionButton


class DialogHeader(QWidget):
    """Draggable title bar with the raven mark, title and close button."""

    def __init__(self, window: QDialog, title: str):
        super().__init__(window)
        self.owner = window
        self.drag_origin: QPoint | None = None
        self.setObjectName("dialogHeader")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(36)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 0, 0)
        row.setSpacing(8)
        mark = raven_mark(16)
        if not mark.isNull():
            emblem = QLabel()
            emblem.setFixedSize(16, 16)
            emblem.setPixmap(mark)
            row.addWidget(emblem, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title = QLabel(title)
        self.title.setObjectName("dialogTitle")
        row.addWidget(self.title, 1, Qt.AlignmentFlag.AlignVCenter)
        self.close_button = CaptionButton("close", "关闭")
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.clicked.connect(window.close)
        row.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignVCenter)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_origin = event.globalPosition().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            distance = (event.globalPosition().toPoint() - self.drag_origin).manhattanLength()
            if distance >= QApplication.startDragDistance():
                self.drag_origin = None
                handle = self.owner.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.drag_origin = None
        super().mouseReleaseEvent(event)


class RavenDialog(QDialog):
    """Frameless QDialog with a themed header; subclasses add content to ``body``."""

    def __init__(self, parent: QWidget | None = None, title: str = ""):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setObjectName("ravenDialog")
        self.setWindowTitle(title)
        self._placed = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        self.header = DialogHeader(self, title)
        outer.addWidget(self.header)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(18, 16, 18, 16)
        self.body.setSpacing(12)
        outer.addLayout(self.body, 1)

    def paintEvent(self, event):
        colors = active_palette()
        radius = window_radius(colors)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(colors.bg))
        painter.setPen(QPen(QColor(colors.line_strong), 1))
        painter.drawRoundedRect(rect, radius, radius)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._placed:
            self._placed = True
            self.center_on_parent()

    def center_on_parent(self) -> None:
        anchor = self.parentWidget().window() if self.parentWidget() is not None else None
        screen = anchor.screen() if anchor is not None else QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        if anchor is not None and anchor.isVisible():
            center = anchor.frameGeometry().center()
        else:
            center = area.center()
        width, height = self.width(), self.height()
        left = max(area.left(), min(center.x() - width // 2, area.right() - width + 1))
        top = max(area.top(), min(center.y() - height // 2, area.bottom() - height + 1))
        self.move(left, top)


class MessageDialog(RavenDialog):
    """Theme-matched replacement for QMessageBox."""

    ROLE_STYLES = {"accept": "primary", "destructive": "dangerButton"}

    def __init__(self, parent, title, text, *, detail: str = "", icon: str | None = None,
                 buttons=(("确定", "accept"),), default: str = "accept"):
        super().__init__(parent, title)
        self.clicked_role: str | None = None
        self._buttons: list[QPushButton] = []
        self.setMinimumWidth(340)
        self.setMaximumWidth(560)
        self.body.setContentsMargins(20, 16, 20, 16)
        self.body.setSpacing(14)

        content = QHBoxLayout()
        content.setSpacing(14)
        if icon:
            badge = QLabel()
            badge.setFixedSize(24, 24)
            badge.setAlignment(Qt.AlignmentFlag.AlignTop)
            colors = active_palette()
            color = colors.danger if icon == "warning" else colors.accent
            badge.setPixmap(glyph(icon, color).pixmap(24, 24))
            content.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        column.setSpacing(8)
        self.message = QLabel(text)
        self.message.setObjectName("dialogMessage")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        column.addWidget(self.message)
        self.detail = QLabel(detail)
        self.detail.setObjectName("dialogDetail")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setVisible(bool(detail))
        column.addWidget(self.detail)
        content.addLayout(column, 1)
        self.body.addLayout(content)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        roles: dict[str, QPushButton] = {}
        for label, role in buttons:
            button = QPushButton(label)
            style = self.ROLE_STYLES.get(role)
            if style:
                button.setObjectName(style)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, value=role: self.choose(value))
            self._buttons.append(button)
            roles.setdefault(role, button)
            row.addWidget(button)
        self.body.addLayout(row)
        if default in roles:
            roles[default].setDefault(True)
            roles[default].setFocus()

    def choose(self, role: str) -> None:
        self.clicked_role = role
        if role == "reject":
            self.reject()
        else:
            self.accept()

    def buttons(self) -> list[QPushButton]:
        return list(self._buttons)

    @classmethod
    def information(cls, parent, title, text, *, detail: str = "") -> None:
        dialog = cls(parent, title, text, detail=detail, icon="info",
                     buttons=(("确定", "accept"),), default="accept")
        dialog.exec()
        dialog.deleteLater()

    @classmethod
    def warning(cls, parent, title, text, *, detail: str = "") -> None:
        dialog = cls(parent, title, text, detail=detail, icon="warning",
                     buttons=(("确定", "accept"),), default="accept")
        dialog.exec()
        dialog.deleteLater()

    @classmethod
    def confirm(cls, parent, title, text, *, accept: str = "确定", reject: str = "取消",
                destructive: bool = False, default_accept: bool = False,
                detail: str = "") -> bool:
        accept_role = "destructive" if destructive else "accept"
        dialog = cls(parent, title, text, detail=detail, icon="question",
                     buttons=((reject, "reject"), (accept, accept_role)),
                     default=accept_role if default_accept else "reject")
        dialog.exec()
        chosen = dialog.clicked_role == accept_role
        dialog.deleteLater()
        return chosen


class TextInputDialog(RavenDialog):
    """Single-line text prompt replacing QInputDialog.getText."""

    def __init__(self, parent, title, label, text=""):
        super().__init__(parent, title)
        self.setMinimumWidth(340)
        self.body.setContentsMargins(20, 16, 20, 16)
        self.body.setSpacing(10)
        prompt = QLabel(label)
        self.body.addWidget(prompt)
        self.edit = QLineEdit(text)
        self.edit.setAccessibleName(label)
        prompt.setBuddy(self.edit)
        self.edit.returnPressed.connect(self.accept)
        self.body.addWidget(self.edit)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        confirm = QPushButton("确定")
        confirm.setObjectName("primary")
        confirm.setAutoDefault(False)
        confirm.setDefault(True)
        confirm.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(confirm)
        self.body.addLayout(row)

    def showEvent(self, event):
        super().showEvent(event)
        self.edit.setFocus()
        self.edit.selectAll()

    def text(self) -> str:
        return self.edit.text()

    @classmethod
    def get_text(cls, parent, title, label, text=""):
        dialog = cls(parent, title, label, text)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        value = dialog.text()
        dialog.deleteLater()
        return value, accepted


def get_text(parent, title, label, text=""):
    return TextInputDialog.get_text(parent, title, label, text)
