import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from raven.dialogs import DialogHeader, MessageDialog, RavenDialog, TextInputDialog, get_text
from raven.library import Preferences, load_cards
from raven.map_page import CategoryDialog
from raven.theme import PALETTES, active_palette, stylesheet, window_radius
from raven.titlebar import CaptionButton
from raven.translation_editor import ImportConfirmation, TranslationDialog
from raven.uninstall import CleanupDialog
from raven.windows import ReferenceWindow


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(stylesheet("copper"))

    def test_message_dialog_buttons_and_roles(self):
        dialog = MessageDialog(
            None, "删除缓存", "确定删除吗？", detail="删除后可重新下载。", icon="warning",
            buttons=(("取消", "reject"), ("删除缓存", "destructive")), default="reject",
        )
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertEqual(dialog.header.title.text(), "删除缓存")
        self.assertEqual([button.text() for button in dialog.buttons()], ["取消", "删除缓存"])
        self.assertEqual(dialog.buttons()[1].objectName(), "dangerButton")
        self.assertTrue(dialog.buttons()[0].isDefault())
        self.assertFalse(dialog.buttons()[1].autoDefault())
        self.assertEqual(dialog.message.text(), "确定删除吗？")
        self.assertEqual(dialog.detail.text(), "删除后可重新下载。")
        self.assertFalse(dialog.detail.isHidden())

    def test_message_dialog_choice_and_reject(self):
        dialog = MessageDialog(None, "标题", "内容", buttons=(("取消", "reject"), ("确定", "accept")))
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.buttons()[1].objectName(), "primary")
        dialog.buttons()[1].click()
        self.assertEqual(dialog.clicked_role, "accept")
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        rejected = MessageDialog(None, "标题", "内容", buttons=(("取消", "reject"), ("确定", "accept")))
        self.addCleanup(rejected.deleteLater)
        rejected.reject()
        self.assertIsNone(rejected.clicked_role)

    def test_confirm_helper_returns_true_only_for_accept(self):
        def click(text):
            def respond(dialog):
                next(button for button in dialog.buttons() if button.text() == text).click()
            return patch.object(MessageDialog, "exec", respond)

        with click("删除"):
            self.assertTrue(MessageDialog.confirm(
                None, "删除标记", "删除该标记？", accept="删除", reject="取消", destructive=True))
        with click("取消"):
            self.assertFalse(MessageDialog.confirm(
                None, "删除标记", "删除该标记？", accept="删除", reject="取消", destructive=True))
        with patch.object(MessageDialog, "exec", lambda dialog: dialog.reject()):
            self.assertFalse(MessageDialog.confirm(None, "删除标记", "删除该标记？"))

    def test_text_input_dialog_accepts_and_cancels(self):
        def type_and_accept(dialog):
            dialog.edit.setText("新标记")
            dialog.edit.returnPressed.emit()
            return dialog.result()

        with patch.object(TextInputDialog, "exec", type_and_accept):
            self.assertEqual(get_text(None, "添加标记", "标记名称", "个人标记1"), ("新标记", True))
        with patch.object(TextInputDialog, "exec", lambda dialog: dialog.reject()):
            self.assertEqual(get_text(None, "添加标记", "标记名称", "个人标记1"), ("个人标记1", False))

    def test_text_input_dialog_focuses_and_selects(self):
        dialog = TextInputDialog(None, "重命名标记", "标记名称", "旧名")
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        self.app.processEvents()
        self.assertIs(dialog.focusWidget(), dialog.edit)
        self.assertEqual(dialog.edit.selectedText(), "旧名")
        dialog.close()

    def test_builtin_dialogs_share_the_frameless_header(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        prefs = Preferences(folder / "preferences.json")
        card = load_cards()[0]
        dialogs = [
            CategoryDialog(None, "新建图注", suggested_name="个人标记1"),
            ImportConfirmation(1, 0, []),
            TranslationDialog(card, prefs),
            CleanupDialog(folder / "RAVEN"),
        ]
        for dialog in dialogs:
            self.addCleanup(dialog.deleteLater)
            with self.subTest(dialog=type(dialog).__name__):
                self.assertIsInstance(dialog, RavenDialog)
                self.assertTrue(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
                self.assertIsInstance(dialog.header, DialogHeader)
                self.assertEqual(dialog.header.title.text(), dialog.windowTitle())
                self.assertIsInstance(dialog.header.close_button, CaptionButton)
                self.assertEqual(dialog.header.close_button.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_window_radius_scales_with_theme(self):
        self.assertEqual(window_radius(PALETTES["copper"]), 8)
        self.assertEqual(window_radius(PALETTES["atlas"]), 8)
        self.assertEqual(window_radius(PALETTES["signal"]), 6)

    def test_main_window_and_dialog_paint_rounded_corners(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        prefs = Preferences(Path(temp.name) / "preferences.json")
        window = ReferenceWindow(load_cards(), prefs)
        self.addCleanup(window.close)
        window.resize(640, 480)
        self.assertTrue(window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertEqual(window.frame_layout.contentsMargins().left(), 1)
        image = QImage(window.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        QWidget.render(window, image)
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(image.pixelColor(window.width() - 1, window.height() - 1).alpha(), 0)
        self.assertEqual(image.pixelColor(30, 24).alpha(), 255)
        self.assertEqual(image.pixelColor(30, window.height() - 24).alpha(), 255)

        window.apply_window_state(True)
        self.assertEqual(window.frame_layout.contentsMargins().left(), 0)
        self.assertEqual(window.header.property("maximizedWindow"), "true")
        if window.tarkov_shell is not None:
            self.assertEqual(window.tarkov_shell.nav.property("maximizedWindow"), "true")
        window.apply_window_state(False)
        self.assertEqual(window.frame_layout.contentsMargins().left(), 1)
        self.assertEqual(window.header.property("maximizedWindow"), "false")
        if window.tarkov_shell is not None:
            self.assertEqual(window.tarkov_shell.nav.property("maximizedWindow"), "false")

        dialog = MessageDialog(None, "标题", "内容")
        self.addCleanup(dialog.deleteLater)
        dialog.resize(360, 180)
        self.assertTrue(dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        canvas = QImage(dialog.size(), QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.GlobalColor.transparent)
        dialog.render(canvas)
        self.assertEqual(canvas.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(canvas.pixelColor(dialog.width() - 1, dialog.height() - 1).alpha(), 0)
        self.assertEqual(canvas.pixelColor(40, 18).alpha(), 255)

    def test_active_palette_follows_the_applied_stylesheet(self):
        for key in ("copper", "atlas", "signal"):
            with self.subTest(theme=key):
                stylesheet(key)
                self.assertEqual(active_palette(), PALETTES[key])
        self.app.setStyleSheet(stylesheet("copper"))


if __name__ == "__main__":
    unittest.main()
