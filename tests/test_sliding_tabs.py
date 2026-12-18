import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from raven.library import Preferences, load_cards
from raven.theme import PALETTES, stylesheet
from raven.titlebar import SEGMENT_DURATION, SEGMENT_INSET, SegmentedTabBar
from raven.windows import STYLE, ReferenceWindow


def expected_selection(bar, index):
    inset = SEGMENT_INSET
    return QRectF(bar.tabRect(index)).adjusted(inset, inset, -inset, -inset)


class SegmentedTabBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(stylesheet("copper"))

    def make_bar(self, count=3, hidden=()):
        bar = SegmentedTabBar(PALETTES["copper"])
        self.addCleanup(bar.close)
        bar.set_animations_enabled(False)
        for index in range(count):
            bar.addTab(f"页签 {index}")
        for index in hidden:
            bar.setTabVisible(index, False)
        bar.resize(420, 40)
        bar.show()
        self.app.processEvents()
        return bar

    def assert_selection(self, bar, index):
        self.assertEqual(bar.indicator_rect(), expected_selection(bar, index))

    def test_selection_snaps_to_the_current_tab(self):
        bar = self.make_bar()
        self.assert_selection(bar, 0)
        bar.setCurrentIndex(1)
        self.app.processEvents()
        self.assertFalse(bar.is_animating())
        self.assert_selection(bar, 1)

    def test_switch_stretches_and_settles(self):
        bar = self.make_bar()
        bar.set_animations_enabled(True)
        start = bar.indicator_rect()
        target = expected_selection(bar, 1)
        bar.setCurrentIndex(1)
        self.assertTrue(bar.is_animating())
        QTest.qWait(100)
        mid = bar.indicator_rect()
        self.assertIsNotNone(mid)
        self.assertGreater(mid.width(), target.width())
        self.assertGreater(mid.center().x(), start.center().x())
        self.assertLess(mid.center().x(), target.center().x())
        QTest.qWait(SEGMENT_DURATION + 80)
        self.assertFalse(bar.is_animating())
        self.assert_selection(bar, 1)

    def test_keyboard_switch_uses_the_same_animation(self):
        bar = self.make_bar()
        bar.set_animations_enabled(True)
        bar.setFocus()
        QTest.keyClick(bar, Qt.Key.Key_Right)
        self.assertEqual(bar.currentIndex(), 1)
        self.assertTrue(bar.is_animating())
        QTest.qWait(SEGMENT_DURATION + 80)
        self.assertFalse(bar.is_animating())
        self.assert_selection(bar, 1)

    def test_hidden_tab_hides_and_restores_the_selection(self):
        bar = self.make_bar(hidden=(2,))
        bar.setCurrentIndex(2)
        self.app.processEvents()
        self.assertIsNone(bar.indicator_rect())
        bar.setCurrentIndex(1)
        self.app.processEvents()
        self.assert_selection(bar, 1)

    def test_resize_during_a_slide_snaps_to_the_target(self):
        bar = self.make_bar()
        bar.set_animations_enabled(True)
        bar.setCurrentIndex(1)
        QTest.qWait(30)
        self.assertTrue(bar.is_animating())
        bar.resize(560, 40)
        self.app.processEvents()
        self.assertFalse(bar.is_animating())
        self.assert_selection(bar, 1)

    def test_tab_text_change_repositions_the_selection(self):
        bar = self.make_bar()
        bar.setCurrentIndex(1)
        bar.setTabText(1, "一个明显更长的页签名称")
        self.app.processEvents()
        self.assert_selection(bar, 1)

    def test_selected_segment_is_painted(self):
        bar = self.make_bar()
        bar.setCurrentIndex(1)
        image = bar.grab().toImage().scaled(bar.size(), mode=Qt.TransformationMode.SmoothTransformation)
        rect = bar.indicator_rect()
        pixel = image.pixelColor(round(rect.left() + 6), round(rect.center().y()))
        self.assertEqual(pixel.name(), PALETTES["copper"].selected)

    def test_disabled_animations_jump_straight_to_the_target(self):
        bar = self.make_bar()
        bar.setCurrentIndex(1)
        self.assertFalse(bar.is_animating())
        self.assert_selection(bar, 1)

    def test_interrupted_slide_continues_from_the_painted_position(self):
        bar = self.make_bar()
        bar.set_animations_enabled(True)
        bar.setCurrentIndex(1)
        QTest.qWait(45)
        painted = bar.indicator_rect()
        bar.setCurrentIndex(2)
        restarted = bar.indicator_rect()
        self.assertTrue(bar.is_animating())
        self.assertAlmostEqual(restarted.left(), painted.left(), places=3)
        self.assertAlmostEqual(restarted.width(), painted.width(), places=3)
        QTest.qWait(SEGMENT_DURATION + 80)
        self.assertFalse(bar.is_animating())
        self.assert_selection(bar, 2)


class HeaderTabIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.cards = load_cards()
        self.preferences = Preferences(self.folder / "preferences.json")

    def assert_selection(self, bar, index):
        self.assertEqual(bar.indicator_rect(), expected_selection(bar, index))

    def test_header_tabs_slide_and_follow_hidden_settings(self):
        window = ReferenceWindow(self.cards, self.preferences)
        self.addCleanup(window.close)
        window.resize(1100, 760)
        window.show()
        self.app.processEvents()
        tabs = window.header.tabs
        self.assertIsInstance(tabs, SegmentedTabBar)
        self.assertEqual(tabs.tabRect(0).width(), tabs.tabRect(1).width())
        self.assertTrue(all(tabs.tabIcon(index).isNull() for index in (0, 1)))
        tabs.set_animations_enabled(True)
        QTest.mouseClick(tabs, Qt.MouseButton.LeftButton, pos=tabs.tabRect(1).center())
        self.assertEqual(window.tabs.currentIndex(), 1)
        self.assertTrue(tabs.is_animating())
        QTest.qWait(SEGMENT_DURATION + 80)
        self.assert_selection(tabs, 1)
        tabs.set_animations_enabled(False)
        tabs.setCurrentIndex(0)
        self.app.processEvents()
        self.assert_selection(tabs, 0)

        window.toggle_settings(True)
        self.app.processEvents()
        self.assertEqual(tabs.currentIndex(), 2)
        self.assertIsNone(tabs.indicator_rect())

        window.toggle_settings(False)
        self.app.processEvents()
        self.assert_selection(tabs, 0)

    def test_header_selection_follows_the_theme(self):
        window = ReferenceWindow(self.cards, self.preferences)
        self.addCleanup(window.close)
        window.show()
        self.app.processEvents()
        tabs = window.header.tabs
        for key in ("copper", "atlas", "signal"):
            with self.subTest(theme=key):
                window.theme = key
                window.apply_appearance()
                self.assertEqual(tabs.indicator_color().name(), QColor(PALETTES[key].accent).name())

    def test_tarkov_mode_hides_and_restores_the_selection(self):
        window = ReferenceWindow(self.cards, self.preferences)
        self.addCleanup(window.close)
        window.show()
        self.app.processEvents()
        tabs = window.header.tabs
        tabs.set_animations_enabled(False)

        window.select_game(1)
        self.app.processEvents()
        self.assertTrue(tabs.isHidden())
        self.assertIsNone(tabs.indicator_rect())

        window.select_game(0)
        self.app.processEvents()
        self.assertFalse(tabs.isHidden())
        self.assert_selection(tabs, tabs.currentIndex())

    def test_compact_header_uses_the_sliding_selection(self):
        window = ReferenceWindow(self.cards, self.preferences, compact=True)
        self.addCleanup(window.close)
        window.show()
        self.app.processEvents()
        tabs = window.header.tabs
        self.assertIsInstance(tabs, SegmentedTabBar)
        tabs.set_animations_enabled(False)
        tabs.setCurrentIndex(1)
        self.app.processEvents()
        self.assert_selection(tabs, 1)


if __name__ == "__main__":
    unittest.main()
