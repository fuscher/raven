import ctypes
import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QPointF, QRectF, Signal
from PySide6.QtWidgets import QGraphicsRectItem
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from raven.hotkey import HotkeyReceiver, KeyboardHookEvent, auto_map_active
from raven.library import Preferences
from raven.map_overlay_controller import MapOverlayController
from raven.map_diagnostics import DiagnosticBatch
from raven.map_page import MapPage
from raven.settings import SettingsPage
from raven.wiki_map import WikiMapCache


class Foreground(QObject):
    changed = Signal(object)
    hwnd = 42

    def window(self):
        return self.hwnd

    def start(self):
        return True

    def stop(self):
        pass


class ControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.prefs = Preferences(root / "prefs.json")
        self.prefs.options.update(overlay_hotkey="Tab", overlay_auto_map=True, map_id="mammon",
                                  overlay_key_mode="hold")
        for i, key in enumerate(("lawson", "stillwater")):
            pixels = random.Random(i).randbytes(1000**2)
            image = QImage(pixels, 1000, 1000, 1000, QImage.Format_Grayscale8)
            image.save(str(root / f"{key}-map.png"))
            (root / f"{key}.json").write_text(json.dumps(
                dict(schema=1, map_id=key, revision=1, markers={})))
        self.maps = WikiMapCache(root)
        self.page = MapPage(self.prefs, False, self.maps)
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.close_overlay)
        self.foreground = Foreground()
        self.now = 0
        self.matcher = Mock(return_value=("lawson", False))
        self.c = MapOverlayController(self.page, foreground=self.foreground, clock=lambda: self.now,
                                      matcher=self.matcher, screen=self.app.primaryScreen)
        self.addCleanup(self.c.stop)
        self.c.configure(True)
        while self.c.queue:
            self.c.prepare_next()
        self.assertEqual(set(self.c.templates), {"lawson", "stillwater"})

    def close_overlay(self):
        if self.page.overlay:
            self.page.overlay.close()
            self.page.overlay.deleteLater()

    def tick(self, ms):
        self.now = self.c.started + ms/1000
        self.c.timer.stop()
        self.c.tick(self.c.request_id)

    def test_switch_uncached_and_preserve_alignment(self):
        mini = MapPage(self.prefs, True, self.maps)
        self.addCleanup(mini.deleteLater)
        self.assertFalse(self.page.wiki)
        self.c.press()
        self.tick(50)
        overlay = self.page.overlay
        self.assertTrue(overlay.isVisible())
        self.assertFalse(overlay.editing)
        self.assertEqual(mini.map_id, "lawson")
        overlay.move(55, 44)
        overlay.zoom_factor = 1.5
        overlay.offset = QPointF(8, 9)
        geometry = overlay.geometry()
        self.c.release()
        self.assertFalse(overlay.isVisible())
        self.matcher.return_value = "stillwater", False
        self.c.press()
        self.tick(50)
        self.assertEqual(self.page.current_map_id(), "stillwater")
        self.assertEqual(overlay.geometry(), geometry)
        self.assertEqual(overlay.zoom_factor, 1.5)
        self.assertEqual(overlay.offset, QPointF(8, 9))
        self.c.release()
        with patch.object(self.prefs, "save") as save:
            self.c.press()
            self.tick(50)
            save.assert_not_called()
        self.prefs.set_option("map_id", "mammon")
        self.assertFalse(overlay.has_layer())
        self.assertEqual(self.c.state, "idle")

    def test_only_one_overlay_across_owners(self):
        self.c.press()
        self.tick(50)
        overlay = self.page.overlay
        other = MapPage(self.prefs, False, self.maps)
        self.addCleanup(other.deleteLater)
        self.assertIs(other.get_overlay(), overlay)
        self.assertFalse(overlay.isVisible())
        self.assertIsNone(self.page.overlay)
        self.assertEqual(self.c.state, "idle")
        self.assertFalse(overlay.has_layer())
        other.refresh_overlay()
        overlay.lock()
        self.assertIs(self.page.get_overlay(), overlay)
        self.assertIsNone(other.overlay)
        self.assertFalse(overlay.isVisible())

    def test_map_identity_and_cancel_before_display(self):
        self.c.press()
        self.tick(50)
        overlay = self.page.overlay
        version = overlay.layer_version
        old_scene = overlay.marker_scene
        self.c.release()
        self.assertTrue(self.page.show_recognized_map("stillwater", self.app.primaryScreen(), lambda: True))
        self.assertEqual(old_scene.items(), [])
        self.assertEqual(overlay.layer_map_id, "stillwater")
        self.assertGreater(overlay.layer_version, version)
        self.assertEqual(overlay.marker_count, len(overlay.marker_scene.items()))
        self.assertFalse(overlay.set_live_markers([], QRectF(0, 0, 100, 100), "lawson"))
        self.assertTrue(overlay.has_layer())
        overlay.hide()
        check = Mock(side_effect=[True, True, False])
        self.assertFalse(self.page.show_recognized_map("lawson", self.app.primaryScreen(), check))
        self.assertFalse(overlay.isVisible())
        self.assertIsNone(overlay.display_version)
        self.assertEqual(self.page.map_id, "stillwater")
        self.assertEqual(self.prefs.options["map_id"], "stillwater")
        self.assertEqual(Preferences(self.prefs.path).options["map_id"], "stillwater")

    def test_transparent_replacement_and_stale_build(self):
        self.c.press()
        self.tick(50)
        overlay = self.page.overlay
        bounds = QRectF(0, 0, 100, 100)

        def marker(x):
            item = QGraphicsRectItem(x, 20, 10, 10)
            item.setBrush(self.page.palette().text())
            return item

        def alpha(x):
            image = overlay.grab().toImage()
            return image.pixelColor(round(image.width()*x/100), round(image.height()/4)).alpha()

        overlay.set_live_markers([marker(20)], bounds, "lawson")
        self.assertGreater(alpha(25), 0)
        def superseded():
            yield marker(20)
            overlay.set_live_markers([marker(70)], bounds, "lawson")

        self.assertFalse(overlay.set_live_markers(superseded(), bounds, "lawson"))
        self.assertEqual(alpha(25), 0)
        self.assertGreater(alpha(75), 0)
        self.assertEqual(overlay.marker_count, 1)
        overlay.display_version -= 1
        self.assertEqual(alpha(75), 0)

    def test_release_focus_and_stale_callback(self):
        self.c.press()
        token = self.c.request_id
        self.c.release()
        self.c.press()
        self.c.tick(token)
        self.foreground.hwnd = None
        self.tick(50)
        self.matcher.assert_not_called()
        self.assertEqual(self.c.state, "idle")
        self.c.press()
        self.assertEqual(self.c.state, "idle")

    def test_default_toggle_release_keeps_open_and_close_does_not_capture(self):
        path = self.prefs.path
        for saved in ({}, {"overlay_key_mode": "invalid"}):
            path.write_text(json.dumps({"options": saved}))
            defaults = Preferences(path)
            self.assertEqual(defaults.options["overlay_key_mode"], "toggle")
        self.prefs.options["overlay_key_mode"] = defaults.options["overlay_key_mode"]
        self.c.press()
        self.c.release()
        self.tick(50)
        self.assertTrue(self.page.overlay.isVisible())
        self.c.press()
        self.c.release()
        self.assertFalse(self.page.overlay.isVisible())
        self.assertEqual(self.matcher.call_count, 1)

    def test_missed_toggle_consumes_close(self):
        self.prefs.options["overlay_key_mode"] = "toggle"
        self.matcher.return_value = None, False
        self.c.press()
        self.c.release()
        for ms in (50, 100, 180):
            self.tick(ms)
        self.assertEqual(self.c.state, "miss")
        self.c.press()
        self.assertEqual(self.c.state, "idle")
        self.assertEqual(self.matcher.call_count, 3)
        self.assertIsNone(self.page.overlay)

    def test_black_then_confirm_and_focus_loss(self):
        self.matcher.side_effect = [OSError(), ("lawson", True), ("lawson", True)]
        self.c.press()
        for ms in (50, 100, 180):
            self.tick(ms)
        self.assertEqual(self.c.state, "visible")
        self.c.focus_changed(9)
        self.assertFalse(self.page.overlay.isVisible())

    def test_conflict_and_expiry(self):
        self.matcher.side_effect = [("lawson", True), ("stillwater", False)]
        self.c.press()
        self.tick(50)
        self.tick(100)
        self.assertEqual(self.c.state, "miss")
        self.c.release()
        self.c.press()
        self.tick(255)
        self.assertEqual(self.matcher.call_count, 2)
        self.assertEqual(self.page.map_id, "mammon")

    def test_failed_save_or_changed_cache(self):
        def reject_save():
            overlay = self.page.overlay
            self.assertTrue(overlay.pending_selection)
            with patch.object(overlay.marker_scene, "render") as render:
                overlay.grab()
                render.assert_not_called()
            return False

        self.c.diagnostics = DiagnosticBatch(Mock(edge_time=None))
        with patch.object(self.prefs, "save", side_effect=reject_save):
            self.c.press()
            self.tick(50)
        self.assertEqual(self.c.trace.selection_result, "保存失败")
        self.assertIsNone(self.c.trace.painted)
        self.assertTrue(self.c.trace.restored)
        self.assertFalse(self.page.overlay.pending_selection)
        self.c.release()
        self.maps.for_map("lawson").image_path().unlink()
        self.c.press()
        self.tick(50)
        self.assertEqual(self.page.map_id, "mammon")
        self.assertFalse(self.page.overlay.isVisible())
        self.assertFalse(self.page.overlay.has_layer())
        self.assertEqual(self.prefs.options["map_id"], "mammon")

    def test_failed_lock_never_publishes_new_selection(self):
        self.assertTrue(self.prefs.save())
        mini = MapPage(self.prefs, True, self.maps)
        self.addCleanup(mini.deleteLater)
        overlay = self.page.get_overlay()
        batch = DiagnosticBatch(Mock(edge_time=None))
        self.c.diagnostics = batch
        with patch.object(overlay, "lock"), patch.object(self.prefs, "save") as save:
            self.c.press()
            self.tick(50)
            save.assert_not_called()
        self.assertEqual(self.c.state, "miss")
        self.assertFalse(overlay.isVisible())
        self.assertEqual(self.page.current_map_id(), "mammon")
        self.assertEqual(mini.map_id, "mammon")
        self.assertEqual(Preferences(self.prefs.path).options["map_id"], "mammon")
        trace = batch.requests[0]
        self.assertTrue(trace.restored)
        self.assertEqual(trace.final_map, "mammon")
        self.assertEqual(trace.selection_result, "显示失败")
        self.c.release()
        self.c.press()
        self.tick(50)
        self.assertTrue(overlay.isVisible())
        self.assertEqual(mini.map_id, "lawson")
        self.assertEqual(Preferences(self.prefs.path).options["map_id"], "lawson")
        self.assertEqual(batch.requests[-1].selection_result, "切图成功")

    def test_readonly_cache_still_matches_and_reloads(self):
        cache = self.maps.for_map("lawson")
        cache.signature_path().write_text("{}")
        messages = []
        self.c.status.connect(messages.append)
        with patch("raven.wiki_map.write_json", side_effect=PermissionError), self.assertLogs():
            self.c.reload()
            while self.c.queue:
                self.c.prepare_next()
        self.assertEqual(self.c.memory_only, {"lawson"})
        self.assertIn("仅本次可用", messages[-1])
        self.c.press()
        self.tick(50)
        self.assertEqual(self.page.map_id, "lawson")
        self.assertTrue(self.page.overlay.isVisible())
        self.c.release()
        self.c.reload()
        while self.c.queue:
            self.c.prepare_next()
        self.assertFalse(self.c.memory_only)
        self.assertNotIn("仅本次可用", messages[-1])

    def test_registration_status_and_recovery(self):
        receiver = HotkeyReceiver(self.c.press)
        self.addCleanup(receiver.deleteLater)
        self.c.bind_input(receiver)
        messages = []
        self.c.status.connect(messages.append)
        self.c.configure(True)
        self.assertFalse(self.c.enabled)
        self.assertIn("快捷键未注册", messages[-1])
        self.assertNotIn("可识别地图", messages[-1])
        receiver.hook, receiver.hook_key, receiver.label = 1, 9, "Tab"
        self.c.configure(True)
        while self.c.queue:
            self.c.prepare_next()
        self.assertIn("可识别地图", messages[-1])
        receiver.hook = None
        self.c.report()
        self.assertIn("快捷键未注册", messages[-1])
        self.c.press()
        self.assertIsNone(self.c.timer)

    def test_settings_and_manual_mode(self):
        prefs = Preferences(self.prefs.path)
        settings = SettingsPage(prefs, None, [])
        self.addCleanup(settings.deleteLater)
        self.assertTrue(settings.auto_map.isChecked())
        self.assertFalse(auto_map_active(prefs.options))
        self.assertFalse(settings.overlay_mode.isEnabled())
        settings.auto_map.click()
        self.assertFalse(settings.auto_map.isChecked())
        self.assertFalse(Preferences(prefs.path).options["overlay_auto_map"])
        prefs.set_option("overlay_hotkey", "M")
        settings.auto_map.click()
        self.assertTrue(auto_map_active(prefs.options))
        self.assertTrue(settings.overlay_mode.isEnabled())
        self.assertEqual(settings.overlay_mode.currentData(), "toggle")
        settings.overlay_mode.setCurrentIndex(settings.overlay_mode.findData("hold"))
        self.assertEqual(Preferences(prefs.path).options["overlay_key_mode"], "hold")
        settings.overlay_mode.setCurrentIndex(settings.overlay_mode.findData("toggle"))
        restored = Preferences(prefs.path)
        self.assertTrue(restored.options["overlay_auto_map"])
        self.assertEqual(restored.options["overlay_key_mode"], "toggle")
        self.c.press()
        self.prefs.set_option("overlay_auto_map", False)
        self.assertFalse(self.c.enabled)
        self.page.open_map_overlay()
        self.matcher.assert_not_called()

    def test_switch_off_hides_overlay_and_stops_recognition(self):
        settings = SettingsPage(self.prefs, None, [])
        self.addCleanup(settings.deleteLater)
        self.c.press()
        self.tick(50)
        self.assertTrue(self.page.overlay.isVisible())
        settings.auto_map.click()
        self.assertFalse(self.page.overlay.isVisible())
        self.assertFalse(self.c.enabled)
        self.assertFalse(self.c.templates)
        self.assertTrue(self.page.toggle_map_overlay(from_hotkey=True))
        self.assertTrue(self.page.overlay.isVisible())
        self.c.escape()
        self.assertTrue(self.page.overlay.isVisible())
        self.assertTrue(self.page.toggle_map_overlay(from_hotkey=True))
        self.assertFalse(self.page.overlay.isVisible())
        self.c.press()
        self.assertEqual(self.matcher.call_count, 1)
        self.assertFalse(Preferences(self.prefs.path).options["overlay_auto_map"])
        settings.auto_map.click()
        self.assertTrue(self.c.enabled)
        self.prefs.set_option("overlay_hotkey", "Ctrl+Alt+F10")
        self.assertFalse(self.c.enabled)
        self.assertTrue(settings.auto_map.isChecked())
        self.assertFalse(settings.overlay_mode.isEnabled())

    def test_actual_timer_is_cancelled_on_release(self):
        self.c.press()
        self.c.release()
        QTest.qWait(75)
        self.matcher.assert_not_called()
        self.c.press()
        QTest.qWait(90)
        self.assertEqual(self.c.state, "visible")
        self.c.release()
        self.assertFalse(self.page.overlay.isVisible())

    def test_cache_change_and_module_exit(self):
        self.c.press()
        self.maps.changed.emit()
        self.assertEqual(self.c.state, "idle")
        self.c.stop()
        self.c.press()
        self.assertFalse(self.c.templates)
        self.matcher.assert_not_called()

    def test_fast_edges_are_ordered(self):
        events = []
        receiver = HotkeyReceiver(lambda: events.append("down"))
        self.addCleanup(receiver.deleteLater)
        receiver.on_release = lambda: events.append("up")
        receiver.user32 = Mock()
        receiver.user32.GetAsyncKeyState.return_value = 0
        receiver.hook_key = 9
        event = KeyboardHookEvent(9, 0, 0, 0, 0)
        with patch.object(receiver, "typing", return_value=False):
            for msg in (receiver.WM_KEYDOWN, receiver.WM_KEYDOWN, receiver.WM_KEYUP, receiver.WM_KEYDOWN):
                receiver._on_key(0, msg, ctypes.addressof(event))
        receiver._dispatch()
        self.assertEqual(events, ["down", "up", "down"])
        self.assertEqual(receiver.user32.CallNextHookEx.call_count, 4)
