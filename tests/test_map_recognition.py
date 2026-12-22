import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication

from raven.map_overlay import map_frame_geometry
from raven.map_recognition import InterfaceEvidence, inspect_frame, recognize, sample_rect
from raven.map_signature import build_template, choose_map, score, signature, valid_blocks
from raven.wiki_map import WikiMapCache


def texture(seed):
    data = random.Random(seed).randbytes(1000*1000)
    return QImage(data, 1000, 1000, 1000, QImage.Format_Grayscale8).copy()


class RecognitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_geometry(self):
        for w, h, expected in [(1920, 1080, (624, 800, 71)), (1280, 720, (416, 533, 47)),
                               (1366, 768, (444, 569, 50)), (2560, 1440, (831, 1068, 95)),
                               (3440, 1440, (1271, 1068, 95)), (3840, 2160, (1247, 1600, 142)),
                               (1536, 864, (499, 640, 57))]:
            x, y, size = expected
            frame = map_frame_geometry(QRect(-w, 90, w, h))
            self.assertEqual(sample_rect(frame), QRect(x-w, y+90, size, size))

    def test_decision(self):
        self.assertIsNone(choose_map({}))
        self.assertIsNone(choose_map(dict(a=.59)))
        self.assertIsNone(choose_map(dict(a=.8, b=.56)))
        self.assertEqual(choose_map(dict(a=.6, b=.35)), "a")
        self.assertEqual(choose_map(dict(a=.9)), "a")
        self.assertFalse(valid_blocks(signature(QImage())))
        image = texture(1)
        a = build_template(image)
        self.assertTrue(valid_blocks(a))
        self.assertAlmostEqual(score(a, a), 1)
        self.assertEqual(score(a, a[:4]+[None]*5), -1)
        self.assertLess(score(a, build_template(texture(2))), .60)
        image.fill(0)
        self.assertFalse(valid_blocks(build_template(image)))
        a[0][0] = float("nan")
        self.assertFalse(valid_blocks(a))

    def test_single_local_grab_and_dpi(self):
        screen = Mock()
        screen.geometry.return_value = QRect(-1536, 0, 1536, 864)
        image = texture(7).copy(0, 0, 76, 76)
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(1.25)
        screen.grabWindow.return_value = pixmap
        blocks = signature(image.copy(2, 2, 72, 72))
        self.assertEqual(recognize(screen, {"x": blocks}), ("x", True))
        screen.grabWindow.assert_called_once_with(0, 497, 638, 61, 61)
        screen.grabWindow.return_value = QPixmap()
        self.assertEqual(recognize(screen, {"x": blocks}), (None, False))

    def test_offset_compares_distinct_maps(self):
        screen = Mock()
        screen.geometry.return_value = QRect(0, 0, 1920, 1080)
        screen.grabWindow.return_value = QPixmap.fromImage(texture(3).copy(0, 0, 75, 75))
        with patch("raven.map_recognition.score", side_effect=[.5, 0, .8, 0] + [0]*14):
            self.assertEqual(recognize(screen, {"a": [], "b": []}, True), ("a", True))
        screen.grabWindow.assert_called_once()

    def test_color_capture_reuses_gray_frame_and_preserves_all_scores(self):
        # Match the old per-crop conversion and dot-product order exactly.
        screen = Mock()
        screen.geometry.return_value = QRect(0, 0, 1920, 1080)
        pixels = random.Random(17).randbytes(139 * 123 * 4)
        image = QImage(pixels, 139, 123, 139 * 4, QImage.Format_RGB32).copy()
        screen.grabWindow.return_value = QPixmap.fromImage(image)
        template = signature(image.copy(66, 2, 71, 71))
        regions = [(66, 2)] + [(64+x, y) for x in (0, 2, 4) for y in (0, 2, 4) if (x, y) != (2, 2)]
        expected = [signature(image.copy(x, y, 71, 71)) for x, y in regions]
        seen = []

        def collect(crop):
            self.assertEqual(crop.format(), QImage.Format_Grayscale8)
            seen.append(signature(crop))
            return seen[-1]

        with patch("raven.map_recognition.signature", side_effect=collect), \
                patch("raven.map_recognition.score", side_effect=[.5] + [.7] * 8):
            self.assertEqual(recognize(screen, {"a": template}, True, interface=InterfaceEvidence()), ("a", True))
        screen.grabWindow.assert_called_once()
        self.assertEqual(seen, expected)
        from statistics import median
        for sample in seen:
            dots = [sum(x*y for x, y in zip(a, b)) for a, b in zip(sample, template) if a and b]
            self.assertEqual(score(sample, template), median(dots))

    def test_edge_evidence_unchanged_when_gray_precedes_dpi_normalization(self):
        for width, height in ((93, 82), (139, 123), (174, 154), (278, 246)):
            with self.subTest(size=(width, height)):
                pixels = random.Random(width).randbytes(width * height * 4)
                image = QImage(pixels, width, height, width * 4, QImage.Format_RGB32).copy()
                before, after = InterfaceEvidence(), InterfaceEvidence()
                inspect_frame(image, before)
                inspect_frame(image.convertToFormat(QImage.Format_Grayscale8), after)
                self.assertEqual(before, after)

    def test_cache_repair_and_invalidation(self):
        with TemporaryDirectory() as folder:
            cache = WikiMapCache(Path(folder))
            texture(1).save(str(cache.image_path()))
            cache.data_path().write_text(json.dumps(dict(schema=1, revision=1, markers={})))
            self.assertTrue(cache.load())
            path = cache.signature_path()
            self.assertIn(path.name, cache.filenames())
            first = cache.prepare_signature()
            self.assertTrue(valid_blocks(first))
            with patch("raven.wiki_map.build_template", side_effect=AssertionError):
                self.assertEqual(cache.prepare_signature(), first)
            for invalid in ("broken", '{"version": 1}', "[]"):
                path.write_text(invalid)
                self.assertEqual(cache.prepare_signature(), first)
            path.write_text("{}")
            with patch("raven.wiki_map.write_json", side_effect=PermissionError), self.assertLogs() as logs:
                self.assertEqual(cache.prepare_signature(), first)
                self.assertTrue(cache.signature_memory_only)
                self.assertEqual(cache.prepare_signature(), first)
            self.assertEqual(len(logs.records), 1)
            self.assertEqual(cache.prepare_signature(), first)
            self.assertFalse(cache.signature_memory_only)
            self.assertTrue(cache.loaded)
            cache.image_path().write_bytes(b"invalid")
            self.assertIsNone(cache.prepare_signature())
