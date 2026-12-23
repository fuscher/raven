import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QComboBox, QPlainTextEdit, QWidget
from raven.dialogs import RavenDialog
from raven.settings import SettingsPage
from scripts.prepare_licenses import HUNT_DATA_FILES, ROOT, wiki_sources, verify_package
from scripts.windows_runtime import microsoft_runtime


class LicenseTests(unittest.TestCase):
    def test_runtime_filter(self):
        for name in (r"PySide6\MSVCP140_2.dll", "shiboken6/VCRUNTIME140_1.DLL",
                     "api-ms-win-crt-runtime-l1-1-0.dll", "ucrtbase.dll", "vc_redist.x64.exe"):
            self.assertTrue(microsoft_runtime(name), name)
        for name in ("RAVEN.exe", "Qt6Core.dll", "python312.dll", "libcrypto-3.dll"):
            self.assertFalse(microsoft_runtime(name), name)

    def test_reject_unapproved_files_in_release(self):
        import io
        import zipfile

        for extra in ("PySide6/msvcp140.dll", "raven/data/unreviewed_weapon_stats.json",
                      "raven/data/unreviewed_points.json"):
            with self.subTest(extra=extra):
                package = io.BytesIO()
                with zipfile.ZipFile(package, "w") as archive:
                    for item in ("ATTRIBUTION.md", "LICENSE", "THIRD_PARTY_NOTICES.md"):
                        archive.write(ROOT / item, "RAVEN/_internal/" + item)
                    for file in (ROOT / "licenses").glob("*.txt"):
                        archive.write(file, "RAVEN/_internal/licenses/" + file.name)
                    for name in HUNT_DATA_FILES:
                        archive.write(ROOT / "raven/data" / name, "RAVEN/_internal/raven/data/" + name)
                    archive.write(ROOT / "packaging/启动帮助.txt", "RAVEN/启动帮助.txt")
                    archive.writestr("RAVEN/_internal/" + extra, b"")
                with self.assertRaisesRegex(ValueError, Path(extra).name):
                    verify_package(package)

    def test_credits_current(self):
        self.assertEqual((ROOT / "licenses/Wiki-Sources.txt").read_text(encoding="utf8"), wiki_sources())

    def test_read_offline(self):
        app = QApplication.instance() or QApplication([])
        page = QWidget()
        self.addCleanup(page.deleteLater)
        SettingsPage.show_licenses(page)
        dialog = page.findChild(RavenDialog)
        choices = dialog.findChild(QComboBox)
        body = dialog.findChild(QPlainTextEdit)
        self.assertTrue(body.isReadOnly())
        self.assertIn("Before The Hunt", body.toPlainText())
        for i in range(choices.count()):
            choices.setCurrentIndex(i)
            self.assertGreater(len(body.toPlainText()), 500)
        for name in ("LGPL-3.0-only", "GPL-3.0-only", "Python", "OpenSSL", "CC-BY-SA-4.0",
                     "Qt-ThirdParty", "PyInstaller", "Wiki-Sources", "mpdecimal"):
            self.assertGreaterEqual(choices.findText(name), 0)
        dialog.close()
        app.processEvents()

    def test_shared_queue_backoff_and_folder_change(self):
        from unittest.mock import Mock
        from raven.wiki_requests import WikiRequests
        app = QApplication.instance() or QApplication([])
        requests = WikiRequests()
        self.addCleanup(requests.timer.stop)
        first, second = Mock(generation=0), Mock(generation=0)
        finish = Mock()
        requests.get(first, "metadata", finish)
        requests.get(second, "stale", finish)
        second.network.get.assert_not_called()
        reply = first.network.get.return_value
        reply.attribute.return_value = 429
        reply.rawHeader.return_value = b"19"
        reply.finished.connect.call_args.args[0]()
        finish.assert_called_once_with(reply, 0)
        self.assertGreater(requests.timer.remainingTime(), 18000)
        second.generation += 1
        requests.get(second, "current", finish)
        requests._next()
        second.network.get.assert_called_once_with("current")
