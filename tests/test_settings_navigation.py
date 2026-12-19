import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from raven.library import Preferences
from raven.settings import SettingsPage
from raven.theme import PALETTES, stylesheet
from raven.wiki import WikiCache


class SettingsNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.prefs = Preferences(root / "preferences.json")
        self.cache = WikiCache(root, [])
        self.page = SettingsPage(self.prefs, self.cache, [])
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)
        self.page.resize(940, 680)
        self.page.show()
        self.app.processEvents()
        self.nav = self.page.nav
        self.style = self.page.nav_style

    @patch("raven.settings.system_animations_enabled", return_value=False)
    def test_compact_rows_click_keyboard_and_themes(self, _):
        self.assertEqual([self.nav.item(i).text() for i in range(self.nav.count())],
                         ["常规", "快捷键", "离线资料", "中文资料"])
        for theme, colors in PALETTES.items():
            self.prefs.set_option("theme", theme)
            self.page.setStyleSheet(stylesheet(theme))
            self.app.processEvents()
            self.assertEqual(self.nav.verticalScrollBar().maximum(), 0)
            for i in range(4):
                rect = self.nav.visualItemRect(self.nav.item(i))
                self.assertEqual(rect.height(), 42)
                QTest.mouseClick(self.nav.viewport(), Qt.LeftButton, pos=rect.center())
                self.assertEqual(self.page.stack.currentIndex(), i)
                self.assertEqual(self.style.position, i)
                frame = self.nav.viewport().grab().toImage()
                pixel = frame.pixelColor(round(6 * frame.devicePixelRatio()),
                                         round(rect.center().y() * frame.devicePixelRatio()))
                self.assertEqual(pixel.name(), colors.accent)
            QTest.keyClick(self.nav, Qt.Key_Up)
            self.assertEqual(self.page.stack.currentIndex(), 2)
            self.assertEqual(self.style.position, 2)

    @patch("raven.settings.system_animations_enabled", return_value=True)
    def test_retarget_while_sliding(self, _):
        self.nav.setCurrentRow(3)
        self.style.slide.setCurrentTime(100)
        self.assertAlmostEqual(self.style.position, 1.5)
        self.nav.setCurrentRow(0)
        self.assertAlmostEqual(self.style.position, 1.5)
        self.style.slide.setCurrentTime(200)
        self.assertEqual(self.style.position, 0)
        self.assertEqual(self.page.stack.currentIndex(), 0)

    def test_about_contains_version_and_uninstall(self):
        with TemporaryDirectory() as folder:
            page = SettingsPage(
                Preferences(Path(folder) / "preferences.json"),
                WikiCache(Path(folder), []),
                [],
            )
            self.addCleanup(page.deleteLater)
            labels = [widget.text() for widget in page.findChildren(QLabel)]
            self.assertTrue(any("RAVEN 渡鸦" in text and "版本" in text for text in labels))
            self.assertEqual(page.uninstall_button.text(), "卸载渡鸦…")
            self.assertIsNotNone(page.uninstall_button.parentWidget())
            page.resize(900, 700)
            page.show()
            self.app.processEvents()
            page.nav.setCurrentRow(0)
            self.assertTrue(page.uninstall_button.isVisible())
