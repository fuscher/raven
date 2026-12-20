import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication
from unittest.mock import Mock
import ctypes

from raven.hotkey import WATCHED, HotkeyReceiver, MouseHookEvent
from raven.map_overlay import MapOverlay, scene_point, screen_point
from raven.quick_marks import QuickMark, QuickMarks


class QuickMarksTests(unittest.TestCase):
    def test_marks_are_isolated_and_numbered(self):
        marks = QuickMarks()
        first = marks.add("a", 10, 20)
        second = marks.add("a", 30, 40)
        other = marks.add("b", 1, 2)
        self.assertEqual((first.number, second.number, other.number), (1, 2, 1))
        self.assertEqual([mark.number for mark in marks.marks("a")], [1, 2])

    def test_remove_keeps_numbers_and_clear_resets(self):
        marks = QuickMarks()
        first = marks.add("a", 10, 20)
        second = marks.add("a", 30, 40)
        self.assertIs(marks.remove(first.id), first)
        self.assertEqual(marks.marks("a"), (second,))
        marks.clear("a")
        replacement = marks.add("a", 50, 60)
        self.assertEqual(replacement.number, 1)

    def test_limit_rejects_new_marks(self):
        marks = QuickMarks(max_per_map=1)
        self.assertIsNotNone(marks.add("a", 0, 0))
        self.assertIsNone(marks.add("a", 1, 1))


class QuickMarkCoordinateTests(unittest.TestCase):
    geometry = QRect(100, 200, 400, 400)
    bounds = QRectF(0, 0, 960, 600)

    def test_round_trip_with_zoom_and_offset(self):
        point = QPointF(320, 470)
        scene = scene_point(point, self.geometry, self.bounds, 1.5, QPointF(20, -10))
        self.assertEqual(scene, QPointF(320, 280))
        restored = screen_point(scene, self.geometry, self.bounds, 1.5, QPointF(20, -10))
        self.assertEqual(restored, point)

    def test_points_outside_target_are_rejected(self):
        self.assertIsNone(scene_point(QPointF(99, 300), self.geometry, self.bounds))
        self.assertIsNone(scene_point(QPointF(510, 300), self.geometry, self.bounds))
        self.assertIsNone(screen_point(QPointF(-1, 20), self.geometry, self.bounds))


class QuickMarkOverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.overlay = MapOverlay()
        self.overlay.setGeometry(100, 200, 400, 400)
        self.overlay.map_bounds = QRectF(0, 0, 960, 600)

    def tearDown(self):
        self.overlay.close()
        self.overlay.deleteLater()

    def test_editing_controls_are_not_map_targets(self):
        self.overlay.controls.setGeometry(0, 0, 120, 30)
        self.assertIsNone(self.overlay.scene_point_for_mark(QPoint(110, 210)))
        self.assertIsNotNone(self.overlay.scene_point_for_mark(QPoint(300, 400)))

    def test_quick_mark_paint_and_feedback_have_content(self):
        self.overlay.layer_map_id = "stillwater"
        self.overlay.quick_mark_map_id = "stillwater"
        self.overlay.quick_marks = (QuickMark("id", 1, 480, 300, "stillwater"),)
        image = QImage(400, 400, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        self.overlay._paint_quick_marks(painter)
        painter.end()
        self.assertTrue(any(image.pixelColor(x, y).alpha() for x in range(400) for y in range(400)))
        self.overlay.show_feedback("已添加标点 1")
        self.assertEqual(self.overlay.feedback_text, "已添加标点 1")
        self.assertTrue(self.overlay.feedback_timer.isActive())


class MouseShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_side_button_event_fires_once_until_release(self):
        fired = Mock()
        receiver = HotkeyReceiver(fired)
        receiver.user32 = Mock()
        receiver.user32.CallNextHookEx.return_value = 17
        receiver.mouse_hook = 1
        receiver.mouse_button = 1
        down = MouseHookEvent()
        down.mouseData = 1 << 16
        self.assertEqual(receiver._on_mouse(0, receiver.WM_XBUTTONDOWN, ctypes.addressof(down)), 17)
        receiver._dispatch()
        self.assertEqual(fired.call_count, 1)
        receiver._on_mouse(0, receiver.WM_XBUTTONDOWN, ctypes.addressof(down))
        receiver._dispatch()
        self.assertEqual(fired.call_count, 1)
        receiver._on_mouse(0, receiver.WM_XBUTTONUP, ctypes.addressof(down))
        receiver._on_mouse(0, receiver.WM_XBUTTONDOWN, ctypes.addressof(down))
        receiver._dispatch()
        self.assertEqual(fired.call_count, 2)

    def _mouse_receiver(self):
        receiver = HotkeyReceiver(Mock())
        receiver.user32 = Mock()
        receiver.user32.RegisterHotKey.return_value = True
        receiver.user32.UnregisterHotKey.return_value = True
        receiver.user32.UnhookWindowsHookEx.return_value = True
        receiver.hook = 3
        receiver.mouse_hook = 1
        receiver.mouse_button = 1
        return receiver

    def test_switching_from_side_button_to_hook_key_releases_mouse(self):
        receiver = self._mouse_receiver()
        try:
            self.assertTrue(receiver._register_hook("M", ord("M"), None))
        finally:
            WATCHED.pop(ord("M"), None)
        self.assertIsNone(receiver.mouse_button)
        self.assertIsNone(receiver.mouse_hook)
        receiver.user32.UnhookWindowsHookEx.assert_called_once_with(1)

    def test_switching_from_side_button_keeps_hook_while_wheel_listened(self):
        receiver = self._mouse_receiver()
        receiver.on_wheel = lambda: None
        try:
            self.assertTrue(receiver._register_hook("N", ord("N"), None))
        finally:
            WATCHED.pop(ord("N"), None)
        self.assertIsNone(receiver.mouse_button)
        self.assertEqual(receiver.mouse_hook, 1)
        receiver.user32.UnhookWindowsHookEx.assert_not_called()

