import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import QApplication

from raven.library import Preferences
from raven.map_page import MapPage
from raven.quick_mark_ui import EMPTY, LIMIT, MISSING, OUTSIDE, banner_plate
from raven.quick_marks import QuickMark
from raven.theme import PALETTES
from raven.wiki_map import WikiMapCache


class QuickMarkUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        image = QImage(32, 32, QImage.Format_Grayscale8)
        image.fill(0)
        image.save(str(root / "stillwater-map.png"))
        (root / "stillwater.json").write_text(json.dumps({
            "schema": 1, "map_id": "stillwater", "revision": 1, "markers": {},
        }))
        self.page = MapPage(Preferences(root / "prefs.json"), WikiMapCache(root))
        self.addCleanup(self.page.deleteLater)
        self.overlay = o = self.page.get_overlay()
        self.addCleanup(o.close)
        o.setAttribute(Qt.WA_DontShowOnScreen)
        self.page.refresh_overlay()
        o.reset_alignment()
        o.setGeometry(QRect(40, 70, 400, 400))
        o.lock()
        self.feedback = o.feedback
        self.clock = self.start_patch("now_ms", 1000)
        self.motion = self.start_patch("system_animations_enabled", True)

    def start_patch(self, name, value):
        patcher = patch("raven.quick_mark_ui." + name, return_value=value)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def at(self, ms):
        self.clock.return_value = ms
        self.feedback.advance()

    def point(self, x, y):
        return self.overlay.mapToGlobal(QPoint(x, y))

    def render(self):
        image = QImage(self.overlay.size(), QImage.Format_ARGB32_Premultiplied)
        image.fill(0)
        with QPainter(image) as painter:
            self.overlay._paint_quick_marks(painter)
            self.feedback.paint_notice(painter)
        return image

    def test_rapid_marks_keep_independent_effects_and_one_notice(self):
        o, f = self.overlay, self.feedback
        version = o.layer_version
        first = self.page.add_quick_mark_at_global(self.point(200, 18))
        self.assertGreater(f.notice_rect(98, 32).top(), 300)
        self.at(1150)
        second = self.page.add_quick_mark_at_global(self.point(110, 150))
        self.assertEqual(f.start, 1000)
        self.assertEqual(f.end, 2150)
        self.assertEqual(set(f.added), {first.id, second.id})
        self.assertEqual(f.latest, second.id)
        self.assertEqual(o.feedback_text, "已添加标点 2")
        self.assertEqual(f.notice_rect(98, 32).top(), 20)
        self.at(1360)
        self.assertEqual(set(f.added), {second.id})
        self.at(2150)
        self.assertFalse(o.feedback_text)
        self.assertEqual(f.latest, second.id)
        self.assertEqual(f.timer.interval(), 700)
        self.at(2850)
        self.assertFalse(f.timer.isActive())
        self.assertIsNone(f.latest)
        self.assertEqual(o.layer_version, version)
        self.assertTrue(o.windowFlags() & Qt.WindowTransparentForInput)

    def test_remove_clears_hit_target_immediately_and_leaves_short_effect(self):
        pos = self.point(120, 150)
        mark = self.page.add_quick_mark_at_global(pos)
        self.at(1450)
        self.assertEqual(self.page.remove_quick_mark_at_global(pos), mark)
        self.assertIsNone(self.overlay.quick_mark_at(pos))
        self.assertEqual(self.overlay.quick_marks, ())
        self.assertEqual(self.overlay.feedback_text, "已移除标点 1")
        self.at(1550)
        self.assertGreater(self.render().pixelColor(120, 150).alpha(), 0)
        self.at(1650)
        self.assertEqual(self.render().pixelColor(120, 150).alpha(), 0)
        self.assertFalse(self.feedback.removed)
        self.page.remove_quick_mark_at_global(pos)
        self.assertEqual(self.feedback.notice, MISSING)

    def test_limits_clear_and_hide_cancel_effects(self):
        f = self.feedback
        self.page.add_quick_mark_at_global(self.point(-5, -5))
        self.assertEqual(f.notice, OUTSIDE)
        self.page.quick_marks.max_per_map = 1
        self.page.add_quick_mark_at_global(self.point(200, 20))
        self.page.add_quick_mark_at_global(self.point(140, 150))
        self.assertEqual(f.notice, LIMIT)
        self.assertGreater(f.notice_rect(110, 32).top(), 300)
        self.assertEqual(self.page.clear_quick_marks(), 1)
        self.assertFalse(f.added)
        self.assertEqual(self.overlay.feedback_text, "已清空 1 个标点")
        self.assertEqual(self.page.clear_quick_marks(), 0)
        self.assertEqual(f.notice, EMPTY)
        self.page.add_quick_mark_at_global(self.point(140, 150))
        self.overlay.hide()
        self.assertFalse(f.timer.isActive())
        self.assertIsNone(f.notice)
        self.assertFalse(f.added)
        self.assertEqual(len(self.page.quick_marks.marks("stillwater")), 1)

    def test_theme_sizes_and_number_width(self):
        o, f = self.overlay, self.feedback
        font = QFont()
        font.setPixelSize(12)
        font.setWeight(QFont.DemiBold)
        metrics = QFontMetrics(font)
        self.assertEqual(f.badge_rect(metrics, "1").width(), 22)
        for label in ("12", "128", "1000"):
            rect = f.badge_rect(metrics, label)
            self.assertGreaterEqual(rect.width(), metrics.horizontalAdvance(label) + 8)
            self.assertEqual(rect.center(), QPointF())
        for key, palette in PALETTES.items():
            o.set_theme(palette)
            for side in (80, 180, 740):
                with self.subTest(theme=key, size=side):
                    o.resize(side, side)
                    o.map_bounds = QRectF(0, 0, side, side)
                    mark = QuickMark("m", 128, side / 2, 14, "stillwater")
                    o.set_quick_marks([mark], "stillwater")
                    f.clear()
                    f.add(mark)
                    self.at(self.clock.return_value + 150)
                    image = self.render()
                    self.assertGreater(image.pixelColor(side // 2, 14).alpha(), 0)
                    box, _ = f.banner_layout(QFont())
                    self.assertGreater(box.top(), side / 2)
                    self.assertGreater(image.pixelColor(box.center().toPoint()).alpha(), 0)
                    self.assertEqual(image.pixelColor(0, 0).alpha(), 0)

    def test_wide_banner_breakpoints_and_numeric_style(self):
        o, f = self.overlay, self.feedback
        f.cleared(128)
        self.assertEqual(f.end - f.start, 1200)
        for side, ratio, height, size, spacing in (
            (299, .80, 32, 14, 1), (300, .80, 38, 15, 1.5),
            (400, .75, 42, 16, 2), (600, .70, 46, 18, 2.5),
            (740, .70, 46, 18, 2.5), (1000, .65, 50, 20, 3),
        ):
            with self.subTest(side=side):
                o.resize(side, side)
                font = QFont()
                box, text = f.banner_layout(font)
                self.assertEqual((box.width(), box.height()), (round(side * ratio), height))
                self.assertEqual(box.top(), 20)
                self.assertEqual(font.pixelSize(), size)
                self.assertEqual(font.letterSpacing(), spacing)
                if side >= 300:
                    self.assertIn("SimSun", font.families())
                    self.assertEqual(font.weight(), QFont.Normal)
                else:
                    self.assertEqual(font.weight(), QFont.DemiBold)
                runs = f.banner_runs(font, text)
                self.assertEqual(runs[1][0], "128")
                self.assertEqual(runs[1][1].pixelSize(), size + 1)
                self.assertLess(sum(run[2] for run in runs), box.width())

    def test_banner_fades_and_removal_duration(self):
        f = self.feedback
        f.remove(QuickMark("m", 3, 500, 500, "stillwater"))
        self.assertEqual(f.end - f.start, 1000)
        box, _ = f.banner_layout(QFont())
        pixel = QPoint(round(box.center().x()), int(box.top()) + 6)
        self.at(1060)
        intro = self.render().pixelColor(pixel).alpha()
        self.at(1120)
        opaque = self.render().pixelColor(pixel).alpha()
        self.assertGreater(opaque, 200)
        self.assertAlmostEqual(intro, opaque / 2, delta=2)
        for t, fraction in ((1800, 1), (1900, .5), (2000, 0)):
            self.at(t)
            self.assertAlmostEqual(self.render().pixelColor(pixel).alpha(), opaque * fraction, delta=2)

    def test_worn_ink_is_cached_and_mirrored(self):
        for width, height, edge in ((518, 46, 171), (405, 42, 134), (72, 24, 8)):
            with self.subTest(width=width):
                plate = banner_plate(width, height, edge)
                self.assertIs(plate, banner_plate(width, height, edge))
                for y in range(height):
                    for x in range(width // 2):
                        self.assertEqual(plate.pixel(x, y), plate.pixel(width - 1 - x, y))
                self.assertGreater(plate.pixelColor(width // 2, height // 2).alpha(), 200)
                self.assertLess(plate.pixelColor(0, height // 2).alpha(), 12)

    def test_banner_is_theme_independent_and_fades_to_clear_edges(self):
        o, f = self.overlay, self.feedback
        o.resize(740, 740)
        f.cleared(128)
        self.at(1200)
        box, text = f.banner_layout(QFont())
        self.assertEqual(text, "已清空 128 个标点")
        self.assertEqual(box.width(), 518)
        self.assertEqual(box.height(), 46)
        self.assertEqual(box.center().x(), 370)
        first = self.render()
        for palette in PALETTES.values():
            o.set_theme(palette)
            self.assertEqual(first, self.render())
        center = int(box.center().x())
        y = int(box.top()) + 6
        self.assertGreater(first.pixelColor(center, y).alpha(), 200)
        for x in (int(box.left()), int(box.right()) - 1):
            self.assertLess(first.pixelColor(x, y).alpha(), 8)
        self.at(2150)
        self.assertLess(self.render().pixelColor(center, y).alpha(), 100)
        self.at(2200)
        self.assertEqual(self.render().pixelColor(center, y).alpha(), 0)

    def test_narrow_banner_retains_action_and_avoids_editor(self):
        o, f = self.overlay, self.feedback
        mark = QuickMark("wide", 128, 500, 500, "stillwater")
        for side in (80, 120, 180, 320):
            o.resize(side, side)
            for action, label in ((f.add, "添加"), (f.remove, "移除")):
                action(mark)
                box, text = f.banner_layout(QFont())
                self.assertIn(label, text)
                self.assertIn("128", text)
                self.assertTrue(QRectF(o.rect()).contains(box))
        o.edit()
        self.app.processEvents()
        for width, height in ((80, 80), (80, 180), (320, 128), (740, 140), (1000, 160)):
            o.resize(width, height)
            for y in (0, 10, (height - 40) // 2, height - 64):
                o.controls.move((width - o.controls.width()) // 2, y)
                for notice in (LIMIT, MISSING, EMPTY, OUTSIDE):
                    with self.subTest(size=(width, height), y=y, notice=notice.text):
                        f.show(notice)
                        box, text = f.banner_layout(QFont())
                        self.assertTrue(text)
                        self.assertTrue(QRectF(o.rect()).contains(box))
                        self.assertFalse(box.intersects(QRectF(o.controls.geometry())))
                        self.assertFalse(box.intersects(QRectF(o.grip.geometry())))

    def test_size_and_capsule_hit_area_are_independent_of_map_zoom(self):
        o = self.overlay
        pos = self.point(200, 200)
        mark = self.page.add_quick_mark_at_global(pos)
        self.at(3000)
        self.assertIsNone(o.quick_mark_at(pos + QPoint(0, 18)))
        self.page.preferences.quick_mark_size_preview.emit(150)
        self.assertEqual(o.quick_mark_at(pos + QPoint(0, 18)), mark)
        self.assertIsNone(o.quick_mark_at(pos + QPoint(0, 18), threshold=14))
        self.page.preferences.set_option("quick_mark_size", 50)
        self.assertEqual(o.quick_mark_at(pos + QPoint(0, 14)), mark)
        self.assertIsNone(o.quick_mark_at(pos + QPoint(0, 15)))
        small = self.render()
        self.page.preferences.set_option("quick_mark_size", 150)
        self.assertEqual(small.pixelColor(215, 200).alpha(), 0)
        self.assertGreater(self.render().pixelColor(215, 200).alpha(), 0)
        o.zoom_factor = 2.0
        o.offset = QPointF(-200, -200)
        capsule = QuickMark("wide", 128, mark.x, mark.y, mark.map_id)
        o.set_quick_marks([capsule], mark.map_id)
        self.assertEqual(o.quick_mark_at(pos + QPoint(22, 0)), capsule)
        self.assertIsNone(o.quick_mark_at(pos + QPoint(0, 22)))
        self.assertEqual(o.zoom_factor, 2.0)
        self.assertEqual(o.offset, QPointF(-200, -200))
        self.assertEqual(o.screen_point(QPointF(mark.x, mark.y)), QPointF(pos))

    def test_reduced_motion_and_editor_avoidance(self):
        self.motion.return_value = False
        self.page.add_quick_mark_at_global(self.point(80, 180))
        self.assertEqual(self.feedback.timer.interval(), 1000)
        self.assertGreater(self.render().pixelColor(80, 180).alpha(), 0)
        self.overlay.edit()
        self.feedback.show(OUTSIDE)
        box = self.feedback.notice_rect(128, 32)
        self.assertFalse(box.intersects(QRectF(self.overlay.controls.geometry())))
        self.at(2200)
        self.assertFalse(self.feedback.timer.isActive())
