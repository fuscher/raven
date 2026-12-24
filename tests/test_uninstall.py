import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog

from raven.library import Preferences, load_cards
from raven.images import image_stem, target_filename, TARGET_WIDTHS
from raven.uninstall import CleanupDialog, check_directory, confirm_cleanup, finish_cleanup, remove_files


class CleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.config = root / "RAVEN"
        self.custom = root / "自定义 资料"
        self.preferences = self.config / "preferences.json"
        prefs = Preferences(self.preferences)
        prefs.options["cache_dir"] = str(self.custom)
        self.assertTrue(prefs.save())
        self.default = prefs.default_cache_root
        cards = load_cards()
        card = next(c for c in cards if c.wiki_image)
        target = next(c for c in cards if c.wiki_image and c.section in TARGET_WIDTHS)
        self.downloads = [
            self.default / (card.section + ".json"),
            self.default / "images" / (image_stem(card) + ".png"),
            self.default / "images" / target_filename(target),
            self.default / "maps/lawson-signature.json",
            self.default / "maps/lawson-map.png",
            self.default / "maps/lawson.json",
        ]
        self.personal = [self.default / "images/个人.png", self.default / "maps/extra.json",
                         self.custom / "other.txt", self.config / "tarkov-markers.json"]
        self.extra = self.custom / "maps/stillwater.json"
        for path in self.downloads + self.personal + [self.extra]:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"test")

    def dialog(self):
        dialog = CleanupDialog(self.config)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.warnings)
        return dialog

    def test_cancel_and_default_scope(self):
        dialog = self.dialog()
        self.assertEqual({root / path for root, path in dialog.selected_files()}, set(self.downloads))
        dialog.reject()
        self.assertTrue(all(p.exists() for p in self.downloads))
        count, errors = remove_files(self.dialog().selected_files())
        self.assertEqual((count, errors), (6, []))
        self.assertTrue(all(p.exists() for p in self.personal + [self.extra, self.preferences]))
        self.assertFalse(any(p.exists() for p in self.downloads))

    def test_opt_in_and_individual_exclusion(self):
        dialog = self.dialog()
        for i in range(dialog.tree.topLevelItemCount()):
            dialog.tree.topLevelItem(i).setCheckState(0, Qt.Checked)
        for item, root, path in dialog.items:
            if root / path == self.downloads[0]:
                item.setCheckState(0, Qt.Unchecked)
        self.assertEqual(remove_files(dialog.selected_files()), (7, []))
        self.assertFalse(self.preferences.exists())
        self.assertFalse(self.extra.exists())
        self.assertTrue(all(p.is_file() for p in self.personal + self.downloads[:1]))

    def test_reject_unsafe_paths_and_report_failed_removal(self):
        with self.assertRaises(OSError):
            check_directory(Path(self.config.anchor))
        removed, errors = remove_files([(self.default, Path("../preferences.json"))])
        self.assertEqual(removed, 0)
        self.assertTrue(errors)
        self.assertTrue(self.preferences.exists())
        with patch.object(Path, "unlink", side_effect=PermissionError):
            removed, errors = remove_files([(self.custom, Path("maps/stillwater.json"))])
        self.assertEqual(removed, 0)
        self.assertTrue(errors)
        self.assertTrue(self.extra.exists())

    def test_confirmed_cleanup_removes_only_selected_data(self):
        with patch.object(CleanupDialog, "exec", return_value=QDialog.Accepted), \
                patch("raven.uninstall.MessageDialog.confirm", return_value=True), \
                patch("raven.uninstall.MessageDialog.information"):
            files = confirm_cleanup(self.config)
            self.assertEqual({root / path for root, path in files}, set(self.downloads))
            self.assertEqual(finish_cleanup(files), 0)
        self.assertTrue(all(path.exists() for path in self.personal + [self.extra, self.preferences]))
        self.assertFalse(any(path.exists() for path in self.downloads))
