import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from raven.library import Preferences, load_cards
from raven.quick_marks import MARK_SIZES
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

    def test_mark_size_drag_keyboard_persistence_and_rollback(self):
        slider = self.page.mark_size
        key = "quick_mark_size"
        self.assertEqual(self.page.mark_percent.text(), "75%")
        self.assertFalse(self.page.mark_reset.isEnabled())
        previews = []
        self.prefs.quick_mark_size_preview.connect(previews.append)
        with patch.object(self.prefs, "save", wraps=self.prefs.save) as save:
            slider.setSliderDown(True)
            slider.setValue(MARK_SIZES.index(125))
            slider.setValue(slider.maximum())
            self.assertEqual(self.page.mark_preview.badge.size_scale, 1.5)
            self.assertEqual(previews, [125, 150])
            self.assertEqual(self.prefs.options[key], 75)
            save.assert_not_called()
            slider.setSliderDown(False)
            save.assert_called_once()
        self.assertEqual(Preferences(self.prefs.path).options[key], 150)
        QTest.keyClick(slider, Qt.Key_Left)
        self.assertEqual(Preferences(self.prefs.path).options[key], 145)
        with patch.object(self.prefs, "save", return_value=False):
            slider.setSliderDown(True)
            slider.setValue(slider.minimum())
            slider.setSliderDown(False)
            self.assertEqual(previews[-1], 145)
            self.assertEqual(self.page.mark_percent.text(), "145%")
            self.assertEqual(self.page.mark_preview.badge.size_scale, 1.45)
        self.page.mark_reset.click()
        self.assertEqual(Preferences(self.prefs.path).options[key], 75)
        self.assertIn("75%", self.page.mark_reset.toolTip())
        slider.setValue(slider.minimum())
        self.assertEqual(Preferences(self.prefs.path).options[key], 50)
        for invalid in (True, 120.0, 45, 74, 102, 151):
            self.assertFalse(self.prefs.set_option(key, invalid))
        self.prefs.path.write_text('{"options":{"quick_mark_size":101}}', encoding="utf8")
        self.assertEqual(Preferences(self.prefs.path).options[key], 75)

    def test_mark_preview_layout(self):
        self.page.resize(618, 390)
        for theme, palette in PALETTES.items():
            self.prefs.set_option("theme", theme)
            self.page.setStyleSheet(stylesheet(theme))
            for percent in (50, 75, 100, 150):
                with self.subTest(theme=theme, percent=percent):
                    self.prefs.set_option("quick_mark_size", percent)
                    self.app.processEvents()
                    self.assertEqual(self.page.stack.currentWidget().horizontalScrollBar().maximum(), 0)
                    self.assertEqual(self.page.mark_preview.badge.palette, palette)
                    self.assertEqual(self.page.mark_preview.badge.size_scale, percent / 100)
                    self.assertTrue(self.page.mark_preview.isVisible())
                    self.assertGreaterEqual(self.page.mark_preview.width(), 168)
                    self.assertLess(self.page.mark_size.geometry().right(), self.page.mark_percent.x())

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

    def test_responsive_pages_preserve_cache_selection(self):
        cards = load_cards()
        cache = WikiCache(self.prefs.path.parent, cards)
        page = SettingsPage(self.prefs, cache, cards)
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        page.cache_path.setText("D:/" + "very-long-folder/" * 15)
        first = next(iter(page.panel.rows))
        page.panel.rows[first][0].setChecked(False)
        for theme in PALETTES:
            self.prefs.set_option("theme", theme)
            page.setStyleSheet(stylesheet(theme))
            for width, height, columns in ((1078, 658, 2), (618, 398, 1)):
                page.resize(width, height)
                for index in range(4):
                    with self.subTest(theme=theme, width=width, index=index):
                        page.nav.setCurrentRow(index)
                        QTest.qWait(25)
                        scroll = page.stack.currentWidget()
                        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                        if columns == 2:
                            self.assertEqual(scroll.verticalScrollBar().maximum(), 0)
                        if index == 2:
                            self.assertEqual(page.panel.columns, columns)
                            self.assertNotIn(first, page.panel.selected())
                            self.assertEqual(page.panel.grid.count(), len(cache.groups))
                        if index == 3:
                            panel = page.translations
                            table = panel.entries
                            self.assertEqual(table.isColumnHidden(2), columns == 1)
                            self.assertEqual(panel.narrow, columns == 1)
                            self.assertEqual(table.horizontalScrollBar().maximum(), 0)
                            self.assertLessEqual(table.horizontalHeader().length(), table.viewport().width())
                            self.assertFalse(table.grab().isNull())
        page.panel.select_all()
        self.assertEqual(page.panel.selected(), list(cache.groups))
        page.panel.select_all()
        self.assertFalse(page.panel.download.isEnabled())

    def test_shortcut_feedback_and_conditional_controls(self):
        self.nav.setCurrentRow(1)
        page = self.page
        self.assertTrue(page.diagnostic_body.isHidden())
        page.diagnostic_header.click()
        self.assertTrue(page.diagnostic_body.isVisible())
        self.assertTrue(page.auto_map.isChecked())
        self.assertTrue(page.mode_controls.isVisible())
        self.assertTrue(page.recognition_status.isHidden())
        page.auto_map.click()
        self.assertTrue(page.mode_controls.isHidden())
        self.assertTrue(page.recognition_status.isHidden())
        self.prefs.set_option("overlay_hotkey", "Ctrl+Alt+F10")
        page.auto_map.click()
        self.assertFalse(page.mode_controls.isVisible())
        self.assertIn("手动模式", page.recognition_status.text())
        self.prefs.set_option("overlay_hotkey", "Tab")
        self.assertTrue(page.mode_controls.isVisible())
        self.assertTrue(page.recognition_status.isHidden())
        key = "quick_mark_hotkey"
        page.shortcut_result(key, "注册失败")
        self.assertTrue(page.shortcut_feedback[key].isVisible())
        page.shortcut_result(key, changed=True)
        self.assertTrue(page.shortcut_feedback[key].isHidden())
        self.assertTrue(page.shortcut_editors[key].property("saved"))
        page.shortcut_result(key, "重复")
        self.assertFalse(page.shortcut_editors[key].property("saved"))
        self.assertFalse(page.success_timers[key].isActive())
