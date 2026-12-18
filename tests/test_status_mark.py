import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QImage, QPainter, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from raven.status_mark import StatusGlyph, StatusLine, normalize_progress, system_animations_enabled
from raven.theme import PALETTES


def render_widget(widget) -> QImage:
    size = widget.sizeHint()
    if not size.isValid() or size.isEmpty():
        size = widget.size()
    widget.resize(size)
    image = QImage(size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        widget.render(painter, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    return image


def painted_pixels(image: QImage) -> int:
    count = 0
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 0:
                count += 1
    return count


class StatusMarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_progress_normalization_and_validation(self):
        glyph = StatusGlyph()
        glyph.set_animations_enabled(False)
        cases = (
            (-0.5, 0.0), (0.0, 0.0), (0.42, 0.42), (1.0, 1.0), (2.0, 1.0),
            (float("nan"), None), (float("inf"), None), (None, None), ("bad", None),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                glyph.set_state("running", value)
                self.assertEqual(glyph.progress, expected)
                self.assertEqual(glyph.status, "running")
        self.assertEqual(normalize_progress(0.25), 0.25)
        glyph.set_state("done", 0.4)
        self.assertIsNone(glyph.progress)
        with self.assertRaises(ValueError):
            glyph.set_state("unknown")

    def test_theme_colors_follow_state(self):
        glyph = StatusGlyph()
        glyph.set_animations_enabled(False)
        for key, palette in PALETTES.items():
            with self.subTest(theme=key):
                glyph.set_colors(palette.accent, palette.success, palette.danger, palette.text)
                expected = {
                    "pending": palette.text,
                    "running": palette.accent,
                    "done": palette.success,
                    "failed": palette.danger,
                    "cancelled": palette.danger,
                }
                for status, color in expected.items():
                    glyph.set_state(status)
                    self.assertEqual(glyph.state_color().name(), color)

    def test_states_render_without_animations(self):
        for key, palette in PALETTES.items():
            glyph = StatusGlyph(size=16)
            glyph.set_colors(palette.accent, palette.success, palette.danger, palette.text)
            glyph.set_animations_enabled(False)
            for status in ("pending", "running", "done", "failed", "cancelled"):
                with self.subTest(theme=key, status=status):
                    progress = 0.5 if status == "running" else None
                    glyph.set_state(status, progress)
                    self.assertFalse(glyph.is_animating)
                    image = render_widget(glyph)
                    self.assertEqual(image.size(), QSize(16, 16))
                    self.assertGreater(painted_pixels(image), 0)

    def test_animations_start_and_stop(self):
        glyph = StatusGlyph()
        glyph.set_animations_enabled(True)
        glyph.show()
        self.app.processEvents()
        glyph.set_state("running", None)
        self.assertTrue(glyph.is_animating)
        QTest.qWait(30)
        self.assertTrue(glyph.is_animating)

        glyph.set_state("running", 0.4)
        QTest.qWait(320)
        self.assertFalse(glyph.is_animating)

        glyph.set_state("done")
        self.assertTrue(glyph.is_animating)
        QTest.qWait(460)
        self.assertFalse(glyph.is_animating)
        self.assertEqual(glyph.status, "done")

        glyph.set_state("failed")
        self.assertTrue(glyph.is_animating)
        QTest.qWait(460)
        self.assertFalse(glyph.is_animating)

        glyph.set_state("running", None)
        self.assertTrue(glyph.is_animating)
        glyph.hide()
        self.app.processEvents()
        self.assertFalse(glyph.is_animating)
        glyph.show()
        self.app.processEvents()
        self.assertTrue(glyph.is_animating)
        glyph.clear()
        self.assertFalse(glyph.is_animating)
        self.assertEqual(glyph.status, "pending")

    def test_disable_animations_renders_final_state(self):
        glyph = StatusGlyph()
        glyph.set_animations_enabled(True)
        glyph.show()
        glyph.set_state("running", None)
        self.assertTrue(glyph.is_animating)
        glyph.set_animations_enabled(False)
        self.assertFalse(glyph.is_animating)
        glyph.set_state("done")
        self.assertFalse(glyph.is_animating)
        image = render_widget(glyph)
        self.assertGreater(painted_pixels(image), 0)

    def test_status_line_methods_and_accessibility(self):
        line = StatusLine(animations_enabled=False)
        self.addCleanup(line.close)
        self.assertTrue(line.isHidden())
        line.show_progress("正在缓存武器图像… 42 / 100", 0.42)
        self.assertFalse(line.isHidden())
        self.assertEqual(line.status, "running")
        self.assertAlmostEqual(line.progress, 0.42)
        self.assertEqual(line.message(), "正在缓存武器图像… 42 / 100")
        self.assertIn("42%", line.accessibleName())
        self.assertIn("正在缓存武器图像", line.accessibleName())
        self.assertFalse(line.glyph.is_animating)

        line.show_done("武器图像缓存完成：150 张")
        self.assertEqual(line.status, "done")
        self.assertIn("已完成", line.accessibleName())

        line.show_failed("武器图像缓存完成：148 张，2 张失败")
        self.assertEqual(line.status, "failed")
        self.assertIn("失败", line.accessibleName())

        line.show_progress("正在缓存武器图像", float("nan"))
        self.assertEqual(line.status, "running")
        self.assertIsNone(line.progress)
        self.assertIn("进行中", line.accessibleName())

        line.clear()
        self.assertTrue(line.isHidden())
        self.assertEqual(line.status, "pending")
        self.assertEqual(line.message(), "")
        self.assertEqual(line.accessibleName(), "")

    def test_success_fades_and_new_messages_cancel_dismissal(self):
        line = StatusLine(animations_enabled=True)
        self.addCleanup(line.close)
        self.assertEqual(line._hold.interval(), 3000)
        line._hold.setInterval(60)
        line.show_done("缓存完成")
        self.assertEqual(line.graphicsEffect().opacity(), 1)
        QTest.qWait(190)
        self.assertTrue(0 < line.graphicsEffect().opacity() < 1)
        line.show_failed("缓存失败")
        QTest.qWait(420)
        self.assertEqual(line.graphicsEffect().opacity(), 1)
        self.assertTrue(line.isVisible())
        self.assertEqual(line.message(), "缓存失败")
        line.show_done("缓存完成")
        line.show_batch("正在缓存工具", 1, 24)
        QTest.qWait(420)
        self.assertTrue(line.isVisible())
        self.assertEqual(line.status, "running")
        for enabled in (True, False):
            line.set_animations_enabled(enabled)
            line.show_done("缓存完成")
            QTest.qWait(430)
            self.assertTrue(line.isHidden())
            self.assertEqual(line.message(), "")
            self.assertFalse(line.accessibleName())

    def test_status_line_wraps_and_keeps_glyph_at_top(self):
        line = StatusLine(animations_enabled=False)
        self.addCleanup(line.close)
        line.resize(220, 80)
        line.show()
        line.show_progress("第一行较长的缓存提示会换行\n第二行\n第三行", 0.5)
        self.app.processEvents()
        label = line.findChild(QLabel, "statusText")
        self.assertIsNotNone(label)
        self.assertTrue(label.wordWrap())
        glyph_y = line.glyph.mapTo(line, QPoint(0, 0)).y()
        self.assertLess(glyph_y, 6)
        self.assertGreater(label.height(), 20)

    def test_animation_setting_toggle_and_system_setting(self):
        self.assertIsInstance(system_animations_enabled(), bool)
        line = StatusLine(animations_enabled=True)
        self.addCleanup(line.close)
        line.show()
        line.show_progress("正在缓存", None)
        self.assertTrue(line.glyph.is_animating)
        line.set_animations_enabled(False)
        self.assertFalse(line.glyph.is_animating)
        line.set_animations_enabled(True)
        self.assertTrue(line.glyph.is_animating)
        line.clear()
        self.assertFalse(line.glyph.is_animating)


if __name__ == "__main__":
    unittest.main()
