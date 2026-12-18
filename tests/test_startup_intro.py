import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QWidget

from raven.startup_intro import StartupIntro
from raven.theme import PALETTES, stylesheet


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
