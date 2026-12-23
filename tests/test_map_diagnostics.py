import csv
import ctypes
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QRect, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication

from raven.diagnostic_panel import DiagnosticPanel
from raven.hotkey import HotkeyReceiver, KeyboardHookEvent, MouseHookEvent
from raven.library import Preferences
from raven.map_diagnostics import DiagnosticBatch, Sample
from raven.map_overlay_controller import MapOverlayController
from raven.map_page import MapPage
from raven.map_recognition import recognize
from raven.map_signature import signature
from raven.settings import SettingsPage
from raven.wiki_map import WikiMapCache


class MockGame(QObject):
    changed = Signal(object)

    def window(self):
        return 9

    def stop(self):
        pass


class DiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        prefs = Preferences(self.root / "prefs.json")
        prefs.options.update(overlay_auto_map=True, overlay_hotkey="Tab", overlay_key_mode="hold")
        cache = WikiMapCache(self.root)
        cache.data = {"markers": {"Compounds": [[45, 50]]}, "revision": 1}
        cache.pixmap = QPixmap(512, 512)
        cache.pixmap.fill()
        cache.source_stamp = Mock(return_value=[1])
        self.page = MapPage(prefs, cache)
        self.settings = SettingsPage(prefs, None, [])
        self.addCleanup(self.settings.deleteLater)
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.close_overlay)
        self.screen = Mock()
        self.screen.geometry.return_value = QRect(0, 0, 1920, 1080)
        pixels = bytes((x*7+y*13) % 256 for y in range(75) for x in range(75))
        image = QImage(pixels, 75, 75, 75, QImage.Format_Grayscale8)
        self.identity = QPixmap.fromImage(image)
        crop = QImage(139, 123, QImage.Format_Grayscale8)
        crop.fill(90)
        for x in (9, 30):
            for y in range(70):
                crop.setPixel(x, y, 0)
        for y in (92, 113):
            for x in range(65, 130):
                crop.setPixel(x, y, 0)
        self.map_crop = QPixmap.fromImage(crop)
        from PySide6.QtGui import QPainter
        painter = QPainter(self.map_crop)
        painter.drawPixmap(64, 0, self.identity)
        painter.end()
        self.screen.grabWindow.return_value = self.map_crop
        self.c = MapOverlayController(self.page, foreground=MockGame(), screen=self.app.primaryScreen)
        self.addCleanup(self.c.stop)
        self.c.enabled = True
        self.c.caches = {"stillwater": cache}
        self.c.sources = {"stillwater": [1]}
        self.c.templates = {"stillwater": signature(image.copy(2, 2, 71, 71)),
                            "lawson": [None] * 9}
        self.c.matcher = lambda _, *a, **kw: recognize(self.screen, *a, **kw)
        self.receiver = HotkeyReceiver(self.c.press)
        self.addCleanup(self.receiver.deleteLater)
        self.receiver.label = "Tab"
        self.receiver.hook_key = 9
        self.receiver.on_release = self.c.release
        self.receiver.user32 = Mock()
        self.receiver.user32.GetAsyncKeyState.return_value = 0
        self.panel = DiagnosticPanel(self.settings, self.c, self.receiver)
        self.panel.choose_folder = Mock(return_value=str(self.root))

    def close_overlay(self):
        if self.page.overlay:
            self.page.overlay.close()
            self.page.overlay.deleteLater()

    def edge(self, down=True, key=9, flags=0, dispatch=True):
        event = KeyboardHookEvent(key, 0, flags, 0, 0)
        msg = self.receiver.WM_KEYDOWN if down else self.receiver.WM_KEYUP
        with patch.object(self.receiver, "typing", return_value=False):
            self.receiver._on_key(0, msg, ctypes.addressof(event))
        if dispatch:
            self.receiver._dispatch()

    def interaction(self):
        self.c.options["overlay_key_mode"] = "toggle"
        self.c.bind_input(self.receiver)
        self.receiver.hook = 1
        self.receiver.user32.SetWindowsHookExW.return_value = 2
        self.receiver.user32.CallNextHookEx.return_value = 17

    def scroll(self, flags=0, message=0x020A):
        event = MouseHookEvent()
        event.flags = flags
        self.assertEqual(self.receiver._on_mouse(0, message, ctypes.addressof(event)), 17)

    def test_suspend_then_close_export_and_reopen(self):
        self.interaction()
        self.panel.toggle()
        for key in (9, 27):
            self.edge()
            self.edge(False)
            self.tick()
            self.app.processEvents()
            self.assertTrue(self.page.overlay.isVisible())
            self.scroll(flags=1)
            self.scroll(message=0x0200)
            self.assertFalse(self.receiver.edges)
            self.scroll()
            self.scroll()
            self.assertEqual(len(self.receiver.edges), 1)
            self.receiver._dispatch()
            self.assertEqual(self.c.state, "suspended")
            self.assertIsNone(self.receiver.mouse_hook)
            self.assertFalse(self.page.overlay.isVisible())
            req = self.c.trace
            hidden = req.hidden, req.close_key
            self.assertTrue(all(hidden))
            self.edge(key=key)
            self.edge(False, key)
            self.assertEqual(self.c.state, "idle")
            self.assertEqual((req.hidden, req.close_key), hidden)
        self.panel.finish()
        data = self.tables()
        self.assertEqual(len(data["请求"]), 2)
        self.assertEqual(self.screen.grabWindow.call_count, 2)
        for row, end in zip(data["请求"], ("MAP_CLOSE", "ESC_CLOSE")):
            flow = [t for t in data["状态流转"] if t["请求ID"] == row["请求ID"]]
            self.assertEqual([t["事件"] for t in flow], ["MAP_OPEN", "MATCH_SUCCESS", "WHEEL", end])
            self.assertEqual([t["新状态"] for t in flow], ["DETECTING", "VISIBLE", "SUSPENDED", "CLOSED"])
            self.assertEqual([t["序号"] for t in flow], list("1234"))
            self.assertGreaterEqual(float(row["内部隐藏毫秒"]), 0)

    def test_early_wheel_and_close_in_same_dispatch(self):
        self.interaction()
        with patch("raven.hotkey.perf_counter", side_effect=AssertionError):
            self.edge()
            self.edge(False)
            token = self.c.request_id
            self.scroll()
            self.edge()
            self.assertEqual(self.c.state, "idle")
            self.assertIsNone(self.c.timer)
            self.c.tick(token)
            self.screen.grabWindow.assert_not_called()

    def test_escape_before_match_repeat_injected_and_idle(self):
        self.interaction()
        self.edge(key=27)
        self.edge(False, 27)
        self.assertEqual(self.c.state, "idle")
        self.edge(dispatch=False)
        self.edge(False, dispatch=False)
        self.edge(key=27)
        self.assertEqual(self.c.state, "idle")
        self.assertIsNone(self.receiver.mouse_hook)
        self.edge()
        self.edge(False)
        self.edge(key=27)  # still held
        self.edge(False, 27)
        self.edge(key=27, flags=16)
        self.assertEqual(self.c.state, "waiting")
        self.edge(key=27)
        self.edge(False, 27)
        self.c.templates.clear()
        self.edge()
        self.edge(False)
        self.assertEqual(self.c.state, "miss")
        self.edge(key=27)
        self.assertEqual(self.c.state, "idle")
        self.screen.grabWindow.assert_not_called()

    def test_wheel_degrades_and_recovers_on_next_open(self):
        self.interaction()
        self.panel.toggle()
        messages = []
        self.c.status.connect(messages.append)
        self.c.memory_only.add("stillwater")
        self.receiver.user32.SetWindowsHookExW.side_effect = [None, OSError(), 2]
        with self.assertLogs() as logs:
            for key in (27, 9):
                self.edge()
                self.edge(False)
                self.tick()
                self.assertEqual(self.c.state, "visible")
                self.assertIn("滚轮暂停不可用", messages[-1])
                self.assertIsNone(self.receiver.on_wheel)
                self.edge(key=key)
                self.edge(False, key)
                self.assertEqual(self.c.state, "idle")
        self.assertEqual(len(logs.records), 1)
        self.edge()
        self.edge(False)
        self.tick()
        self.assertNotIn("滚轮暂停不可用", messages[-1])
        self.scroll()
        self.receiver._dispatch()
        self.assertEqual(self.c.state, "suspended")
        self.edge()
        self.panel.finish()
        rows = self.tables()["请求"]
        self.assertEqual([r["滚轮监听"] for r in rows], ["降级", "降级", "正常"])
        self.assertEqual(rows[0]["仅内存指纹地图"], "stillwater")
        self.assertEqual(rows[0]["快捷键状态"], "已注册")
        self.assertEqual(rows[0]["选图提交结果"], "同图复用")
        self.assertEqual(self.screen.grabWindow.call_count, 3)

    def test_escape_visible_then_disable(self):
        self.interaction()
        self.edge()
        self.edge(False)
        self.tick()
        self.edge(key=27)
        self.assertFalse(self.page.overlay.isVisible())
        self.assertIsNone(self.receiver.mouse_hook)
        self.c.stop()
        self.assertIsNone(self.receiver.on_escape)
        self.edge(key=27, dispatch=False)
        self.assertFalse(self.receiver.edges)

    def test_hold_release_focus_and_stale_scroll(self):
        self.interaction()
        self.c.options["overlay_key_mode"] = "hold"
        self.edge()
        stale = self.receiver.on_wheel
        self.scroll()
        self.receiver._dispatch()
        self.assertEqual(self.c.state, "suspended")
        self.edge(False)
        self.assertEqual(self.c.state, "idle")
        self.edge()
        stale()
        self.assertEqual(self.c.state, "waiting")
        self.scroll()
        self.receiver._dispatch()
        self.c.focus_changed(123)
        self.assertEqual(self.c.state, "idle")
        self.edge(False)
        self.screen.grabWindow.assert_not_called()

    def tick(self):
        self.c.timer.stop()
        self.c.tick(self.c.request_id)

    def tables(self):
        folders = list(self.root.glob("Hunt-*"))
        self.assertEqual(len(folders), 1)
        data = {}
        for p in folders[0].glob("*.csv"):
            with p.open(encoding="utf-8-sig", newline="") as stream:
                data[p.stem.split("-")[-1]] = list(csv.DictReader(stream))
        self.assertEqual(len(data), 5)
        return data

    def test_default_off_skips_diagnostic_clocks_and_files(self):
        with patch("raven.hotkey.perf_counter", side_effect=AssertionError), \
             patch("raven.map_recognition.perf_counter", side_effect=AssertionError):
            self.edge()
            self.tick()
            self.edge(False)
        self.assertIsNone(self.c.diagnostics)
        self.assertIsNone(self.c.trace)
        self.screen.grabWindow.assert_called_once()
        self.assertEqual(list(self.root.glob("Hunt-*")), [])

    def test_full_trace_hold_and_export(self):
        self.settings.diagnostic_toggle.click()
        self.edge()
        self.tick()
        self.assertEqual(self.c.state, "visible")
        self.app.processEvents()
        self.page.overlay.repaint()
        req = self.c.trace
        self.assertIsNotNone(req.painted)
        paint = req.painted
        self.page.overlay.repaint()
        self.assertEqual(req.painted, paint)
        self.edge(False)
        self.assertIsNotNone(req.hidden)
        self.assertIsNone(self.page.overlay.trace)
        self.assertFalse(list(self.root.glob("Hunt-*")))
        self.settings.diagnostic_toggle.click()
        self.assertFalse(self.receiver.measure_edges)
        data = self.tables()
        row = data["请求"][0]
        self.assertEqual(row["内部状态"], "已首绘")
        self.assertEqual(row["预测地图"], "stillwater")
        self.assertEqual(row["实际抓取次数"], "1")
        self.assertEqual(row["悬浮窗实例ID"], self.page.overlay.instance_id)
        self.assertEqual(row["提交图层地图"], "stillwater")
        self.assertEqual(row["首绘图层地图"], row["预测地图"])
        self.assertEqual(row["提交图层版本"], row["首绘图层版本"])
        self.assertEqual(row["提交图注数"], row["首绘图注数"])
        self.assertEqual(row["进程内可见图层窗数"], "1")
        if self.app.platformName() == "windows":
            self.assertGreaterEqual(int(row["桌面可见图层窗数"]), 1)
        self.assertEqual(row["地图真值"], "")
        self.assertEqual(row["结果"], "")
        self.assertEqual(data["批次"][0]["快捷键"], "")
        for key in ("按键派发毫秒", "内部首绘毫秒", "内部隐藏毫秒", "提交耗时毫秒"):
            self.assertGreaterEqual(float(row[key]), 0)
        sample = data["采样"][0]
        self.assertEqual(sample["请求ID"], row["请求ID"])
        self.assertEqual(sample["有效块数"], "9")
        self.assertEqual(sample["结果"], "命中")
        self.assertEqual(sample["中心或偏移"], "中心")
        self.assertAlmostEqual(float(sample["抓屏毫秒"]) + float(sample["处理毫秒"]),
                               float(sample["合计毫秒"]), places=3)
        self.assertNotIn("Tab", str(data))
        self.assertNotIn(str(self.root), str(data))

    def test_submillisecond_clock_independent_of_scheduler(self):
        self.panel.toggle()
        self.c.clock = lambda: 0
        self.edge()
        with patch("raven.map_recognition.perf_counter", side_effect=[10., 10.000125, 10.000250, 10.000750, 10.000875]):
            self.tick()
        trace = self.c.trace
        self.assertGreaterEqual(trace.dispatch, trace.key_down)
        self.assertLess(trace.dispatch - trace.key_down, 1)
        self.edge(False)
        self.panel.finish()
        row = self.tables()["采样"][0]
        self.assertEqual(float(row["抓屏毫秒"]), .125)
        self.assertEqual(float(row["处理毫秒"]), .75)
        self.assertEqual(float(row["合计毫秒"]), .875)
        self.assertEqual(float(row["预处理毫秒"]), .125)
        self.assertEqual(float(row["中心匹配毫秒"]), .5)
        self.assertEqual(row["偏移追加匹配毫秒"], "")

    def test_retry_errors_empty_black(self):
        self.panel.toggle()
        black = QPixmap(139, 123)
        black.fill()
        self.screen.grabWindow.side_effect = [OSError("sensitive path"), QPixmap(), black]
        self.edge()
        for _ in range(3):
            self.tick()
        self.edge(False)
        self.panel.finish()
        data = self.tables()
        self.assertEqual(data["请求"][0]["内部状态"], "未显示")
        self.assertEqual([s["计划时隙毫秒"] for s in data["采样"]], ["50", "100", "180"])
        self.assertEqual([s["失败原因"] for s in data["采样"]],
                         ["抓取异常", "空图或采样尺寸异常", "有效块不足"])
        self.assertNotIn("sensitive", str(data))

    def non_map(self):
        # Continuous gradients across both frame locations with unrelated texture.
        import random
        rng = random.Random(1080)
        data = bytes(35 + x//2 + y//2 + rng.randrange(12)
                     for y in range(123) for x in range(139))
        return QPixmap.fromImage(QImage(data, 139, 123, 139, QImage.Format_Grayscale8))

    def test_non_map_reset_and_next_press_opens(self):
        self.interaction()
        self.panel.toggle()
        outside = self.non_map()
        self.screen.grabWindow.side_effect = [outside]*3 + [self.map_crop]
        self.edge()
        self.edge(False)
        for _ in range(3):
            self.tick()
        self.assertEqual(self.c.state, "idle")
        self.assertIsNone(self.receiver.mouse_hook)
        self.edge()
        self.tick()
        self.assertEqual(self.c.state, "visible")
        self.edge(False)
        self.edge()
        self.panel.finish()
        data = self.tables()
        self.assertEqual(data["请求"][0]["非地图自动复位"], "是")
        self.assertEqual(data["请求"][0]["连续非地图低分次数"], "2")
        self.assertEqual(data["状态流转"][1]["事件"], "NON_MAP_RESET")
        self.assertEqual([s["界面判断"] for s in data["采样"]], ["非地图"]*3 + ["地图"])
        self.assertEqual(self.screen.grabWindow.call_count, 4)
        self.screen.grabWindow.assert_called_with(0, 558, 798, 139, 123)

    def test_normal_non_map_reset_without_diagnostics(self):
        self.interaction()
        self.screen.grabWindow.return_value = self.non_map()
        with patch("raven.map_recognition.perf_counter", side_effect=AssertionError):
            self.edge()
            self.edge(False)
            for _ in range(3):
                self.tick()
        self.assertEqual(self.c.state, "idle")
        self.assertIsNone(self.c.trace)
        self.assertEqual(self.screen.grabWindow.call_count, 3)
        self.assertIsNone(self.page.overlay)

    def test_conflicting_identity_neither_displays_nor_resets(self):
        self.interaction()
        self.screen.grabWindow.return_value = self.non_map()
        self.edge()
        self.edge(False)
        with patch("raven.map_recognition.score", side_effect=[.9, .1]*3):
            for _ in range(3):
                self.tick()
        self.assertEqual(self.c.state, "miss")
        self.assertIsNone(self.page.overlay)

    def test_map_without_identity_and_uncertain_frames_keep_toggle(self):
        self.interaction()
        outside = self.non_map()
        for frames in ([self.map_crop, outside, outside], [outside, QPixmap(), outside],
                       [outside, outside, self.map_crop], [outside, outside, OSError()]):
            self.screen.grabWindow.side_effect = frames
            self.edge()
            self.edge(False)
            with patch("raven.map_recognition.score", return_value=.1):
                for _ in range(3):
                    self.tick()
            self.assertEqual(self.c.state, "miss")
            self.edge()
            self.edge(False)
            self.assertEqual(self.c.state, "idle")
        self.assertIsNone(self.page.overlay)

    def test_fast_cancel_and_toggle(self):
        self.panel.toggle()
        self.edge()
        self.edge(False)
        self.c.options["overlay_key_mode"] = "toggle"
        self.edge()
        self.tick()
        self.app.processEvents()
        self.edge(False)
        self.edge()
        self.panel.finish()
        first, second = self.tables()["请求"]
        self.assertEqual(first["内部状态"], "取消")
        self.assertEqual(first["实际抓取次数"], "0")
        self.assertTrue(second["内部隐藏毫秒"])

    def test_export_failure_retry_and_copy(self):
        self.panel.toggle()
        self.edge()
        self.edge(False)
        self.panel.export_copy()
        self.assertIsNotNone(self.c.diagnostics)
        with patch.object(self.panel.batch, "export", side_effect=OSError):
            self.panel.finish()
        self.assertFalse(self.receiver.measure_edges)
        self.assertTrue(self.panel.failed)
        self.assertTrue(self.settings.diagnostic_export.isEnabled())
        self.panel.export_copy()
        self.assertFalse(self.panel.failed)
        self.assertEqual(len(list(self.root.glob("Hunt-*"))), 2)

    def test_limit_and_shutdown(self):
        self.panel.toggle()
        self.panel.batch.limit = 1
        for _ in range(2):
            self.edge()
            self.edge(False)
        self.c.stop()
        self.panel.finish()
        data = self.tables()
        self.assertEqual(len(data["请求"]), 1)
        self.assertIn("超限未记录 1", data["批次"][0]["备注"])

    def test_diagnostic_offset_and_quantiles(self):
        batch = DiagnosticBatch(self.receiver)
        req = batch.begin(perf_counter(), "lawson", "hold", 2, self.app.primaryScreen())
        self.screen.grabWindow.return_value = self.identity
        sample = Sample(100)
        with patch("raven.map_recognition.score", side_effect=[.5, 0, .8, 0] + [0]*14):
            self.assertEqual(recognize(self.screen, self.c.templates, True, sample_record=sample),
                             ("stillwater", True))
        self.assertEqual(sample.path, "偏移")
        self.assertTrue(sample.confirm)
        self.assertEqual(Sample(100, start=req.dispatch + .0995).deviation(req), -.5)
        self.assertGreaterEqual(sample.offset_end, sample.center_end)
        self.assertGreaterEqual(sample.center_end, sample.prepared)
        req.samples = [Sample(50, start=0, grabbed=i/1000, end=i/1000) for i in range(1, 101)]
        self.assertIn(["局部抓屏", 100, 50.0, 95.0, 99.0, 100.0], list(batch.summary()))
