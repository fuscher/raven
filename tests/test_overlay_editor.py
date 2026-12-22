import ctypes
from ctypes import wintypes
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from weakref import ref

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from raven.hotkey import HUNT_SHORTCUTS
from raven.map_overlay import MapOverlay, default_overlay_geometry
from raven.theme import PALETTES


class OverlayEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = QWidget()
        self.owner.map_id = "stillwater"
        self.owner.preferences = SimpleNamespace(options=dict(HUNT_SHORTCUTS))
        self.overlay = overlay = MapOverlay()
        self.addCleanup(overlay.deleteLater)
        self.addCleanup(overlay.close)
        self.owner.overlay = overlay
        overlay.owner = ref(self.owner)
        overlay.set_live_markers([], QRectF(0, 0, 1000, 1000), "stillwater")
        overlay.start_alignment(QRect(60, 80, 520, 420))
        self.bar = overlay.controls
        self.app.processEvents()

    def test_responsive_modes_and_help(self):
        bar = self.bar
        for theme, palette in PALETTES.items():
            bar.set_theme(palette)
            for width in (740, 360, 240, 180, 80):
                with self.subTest(theme=theme, width=width):
                    self.overlay.resize(width, max(80, width // 2))
                    self.app.processEvents()
                    self.assertTrue(self.overlay.rect().contains(bar.geometry()))
                    self.assertFalse(bar.geometry().intersects(self.overlay.grip.geometry()))
                    self.assertLessEqual(abs(bar.geometry().center().x() - self.overlay.rect().center().x()), 1)
                    self.assertTrue(bar.lock_button.isVisible())
                    self.assertEqual(bar.more.isVisible(), width < 360)
                    self.assertEqual(bar.percent.isVisible(), width >= 240)
                    self.assertEqual(bar.handle.isVisible(), width >= 360)
                    for button in bar.buttons.values():
                        if button.isVisible():
                            self.assertTrue(bar.rect().contains(button.geometry()))
        with patch.object(bar.more_menu, "popup"):
            bar.more.click()
            self.assertTrue(all(action.isVisible() for action in bar.zoom_actions))
            bar.zoom_actions[0].trigger()
            self.assertEqual(bar.percent.text(), "115%")
            bar.zoom_actions[1].trigger()
            self.assertEqual(bar.percent.text(), "100%")
        with patch.object(bar.help_menu, "popup"):
            self.owner.preferences.options["overlay_edit_hotkey"] = "Ctrl+F8"
            self.overlay.set_shortcut_label("Tab")
            bar.show_help()
            labels = [a.text() for a in bar.help_menu.actions()]
            self.assertIn("显示 / 隐藏\tTab", labels)
            self.assertIn("编辑模式\tCtrl+F8", labels)

    def test_open_help_blocks_quick_marks_over_menu(self):
        bar = self.bar
        bar.show_help()
        self.app.processEvents()
        point = bar.help_menu.geometry().center()
        self.assertTrue(bar.menu_contains(point))
        self.assertIsNone(self.overlay.scene_point_for_mark(point))
        bar.lock_button.click()
        self.assertFalse(bar.help_menu.isVisible())
        self.assertFalse(bar.menu_contains(point))

    def test_drag_zoom_reset_and_mark_exclusions(self):
        o, bar = self.overlay, self.bar
        original = o.geometry()
        initial = bar.pos()
        handle = bar.handle.geometry().center()
        QTest.mousePress(bar, Qt.LeftButton, pos=handle)
        QTest.mouseMove(bar, handle + QPoint(20, 65))
        QTest.mouseRelease(bar, Qt.LeftButton, pos=handle)
        self.assertNotEqual(bar.pos(), initial)
        self.assertEqual(o.geometry(), original)
        self.assertEqual(o.offset, QPointF())
        self.assertIsNone(o.scene_point_for_mark(o.mapToGlobal(bar.geometry().center())))
        self.assertIsNone(o.scene_point_for_mark(o.mapToGlobal(o.grip.geometry().center())))
        o.offset = QPointF(10, -20)
        anchor = QPointF(138, 228)
        screen = anchor + QPointF(o.pos())
        before = o.scene_point(screen)
        o.zoom_by_step(1, anchor)
        self.assertLess((o.scene_point(screen) - before).manhattanLength(), 0.001)
        self.assertEqual(bar.percent.text(), "115%")
        o.zoom_by_step(-1, anchor)
        bar.plus.click()
        bar.percent.click()
        self.assertEqual(o.zoom_factor, 1.0)
        self.assertLess((o.offset - QPointF(10, -20)).manhattanLength(), 0.001)
        self.assertEqual(o.geometry(), original)
        for factor, label, button in [(20, "800%", bar.plus), (0.01, "25%", bar.minus)]:
            o.zoom_to(factor)
            self.assertFalse(button.isEnabled())
            self.assertEqual(bar.percent.text(), label)
        bar.reset.click()
        self.assertEqual(o.geometry(), default_overlay_geometry(o.screen().geometry()))
        self.assertEqual(o.offset, QPointF())
        self.assertIsNone(bar.position)
        self.assertEqual(bar.percent.text(), "100%")

    def test_resize_feedback_and_locked_state(self):
        o, bar = self.overlay, self.bar
        with patch.object(QApplication, "mouseButtons", return_value=Qt.LeftButton):
            o.resize(440, 360)
            self.app.processEvents()
            self.assertEqual(o.size_opacity, 1.0)
            self.assertTrue(o.size_timer.isActive())
        with patch("raven.map_overlay.system_animations_enabled", return_value=False):
            QTest.qWait(340)
        self.assertEqual(o.size_opacity, 0.0)
        bar.plus.click()
        saved = o.geometry(), o.offset, o.zoom_factor
        bar.lock_button.click()
        self.assertFalse(bar.isVisible())
        self.assertFalse(o.grip.isVisible())
        self.assertTrue(o.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(o.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        o.edit()
        self.assertTrue(bar.isVisible())
        self.assertFalse(o.windowFlags() & Qt.WindowTransparentForInput)
        self.assertEqual((o.geometry(), o.offset, o.zoom_factor), saved)
        self.assertEqual(bar.percent.text(), "115%")
        bar.hide_button.click()
        self.assertFalse(o.isVisible())

    def test_native_click_through_after_lock(self):
        if QApplication.platformName() != "windows":
            self.skipTest("需要 Windows 原生 Qt 平台")
        get_style = ctypes.WinDLL("user32").GetWindowLongW
        get_style.argtypes = (wintypes.HWND, ctypes.c_int)
        mask = 0x00000020 | 0x08000000  # WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
        self.bar.lock_button.click()
        self.assertEqual(get_style(int(self.overlay.winId()), -20) & mask, mask)
        self.overlay.edit()
        self.assertEqual(get_style(int(self.overlay.winId()), -20) & mask, 0)
