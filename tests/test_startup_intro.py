import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QWidget

from raven import ASSETS_DIR
from raven.startup_intro import StartupIntro
from raven.theme import PALETTES, raven_mark, stylesheet


class StartupIntroTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget()
        self.window.setStyleSheet(stylesheet("copper"))
        self.window.resize(640, 400)
        self.field = QLineEdit(self.window)
        self.field.setFocus()
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.close)

    def test_relief_icon_and_transparent_brand(self):
        icon = QIcon(str(ASSETS_DIR / "raven-relief.ico"))
        self.assertEqual({size.width() for size in icon.availableSizes()},
                         {16, 20, 24, 32, 40, 48, 64, 96, 128, 256})
        tile = icon.pixmap(256, 256).toImage()
        self.assertLess(tile.pixelColor(0, 0).alpha(), 10)
        self.assertGreater(tile.pixelColor(30, 175).alpha(), 245)
        for height in (18, 22):
            mark = raven_mark(height)
            self.assertEqual(mark.deviceIndependentSize().height(), height)
            image = mark.toImage()
            self.assertLess(image.pixelColor(height // 4, height * 4 // 3).alpha(), 10)
            top = image.pixelColor(height, height // 3)
            bottom = image.pixelColor(height, height * 3 // 2)
            self.assertGreater(bottom.alpha(), 245)
            self.assertGreater(top.red(), bottom.red())

    def test_artwork_and_live_reveal(self):
        # Use static content so focus and hover styles cannot change the reference.
        self.field.hide()
        label = QLabel("Live window", self.window)
        label.move(230, 190)
        label.show()
        original = self.window.grab().toImage()
        for name, palette in PALETTES.items():
            with self.subTest(theme=name):
                intro = StartupIntro(self.window, palette)
                intro.play()
                intro._animation.pause()
                self.assertFalse(intro._sheet.isNull())
                self.assertFalse(intro._wordmark.isNull())
                intro._advance(0)
                background = self.window.grab().toImage()
                intro._advance(300)
                moving = self.window.grab().toImage()
                intro._advance(600)
                settled = self.window.grab().toImage()
                self.assertNotEqual(moving, settled)
                self.assertNotEqual(background, settled)
                intro._advance(1050)
                self.assertEqual(self.window.grab().toImage(), original)
                intro.dismiss()

    def test_natural_finish_after_focus_target_removed(self):
        intro = StartupIntro(self.window, PALETTES["copper"])
        intro.play()
        self.field.deleteLater()
        QTest.qWait(1250)
        self.assertFalse(self.window.findChildren(StartupIntro))

    def test_resize_skip_and_focus(self):
        for key in (True, False):
            intro = StartupIntro(self.window, PALETTES["copper"])
            intro.play()
            self.window.resize(810, 510)
            self.assertEqual(intro.geometry(), self.window.rect())
            if key:
                QTest.keyClick(intro, Qt.Key.Key_Escape)
            else:
                QTest.mouseClick(intro, Qt.MouseButton.LeftButton)
            self.assertTrue(intro.isHidden())
            self.assertTrue(self.field.hasFocus())
