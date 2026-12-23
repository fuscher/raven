import os
import tempfile
import unittest
from pathlib import Path
from queue import Empty
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QWidget
from raven.library import Preferences, load_cards
from raven.settings import SettingsPage
from raven.update_checker import UpdateInfo
from raven.update_flow import Preparation, UpdateController, supported
from raven.updater import UpdateError


class UpdateFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.prefs = Preferences(self.root / "prefs.json")
        self.window = QWidget()
        self.window.settings = SettingsPage(self.prefs, None, load_cards(), hunt_only=True)
        self.addCleanup(self.window.settings.deleteLater)
        self.addCleanup(self.window.deleteLater)
        with patch("raven.update_flow.portable_install", return_value=self.root):
            self.flow = UpdateController(self.window, self.prefs)
        self.flow.background.stop()
        self.info = UpdateInfo("0.1.0b3", "", (), download_url=(
            "https://github.com/fuscher/raven/releases/download/v0.1.0b3-hunt/RAVEN-0.1.0b3-win64-Hunt.zip"),
            download_size=1024, sha256="a"*64)

    def test_automatic_preparation_and_exit(self):
        job = self.root / "job.json"
        with patch("raven.update_flow.prepare_update", return_value=job), patch("raven.update_flow.MessageDialog") as dlg:
            self.flow.available(self.info)
            task = self.flow.task
            event = task.events.get(timeout=2)
            task.events.put(event)
            self.flow.poll()
            self.assertEqual(self.flow.ready, job)
            dlg.assert_not_called()
        with patch("raven.update_flow.launch_prepared", return_value=True) as launch:
            with patch("raven.update_flow.playing", return_value=True):
                self.flow.clicked()
                self.assertFalse(self.flow.restart)
            self.flow.shutdown(True)
            launch.assert_called_once_with(job, restart=False)
        task.thread.join(1)
        self.assertTrue(task.accepted.is_set())
        self.assertEqual(self.prefs.options["update_expected"], self.info.version)

    def test_modes_and_skip(self):
        combo = self.window.settings.update_mode
        self.assertEqual(combo.currentData(), "auto")
        with patch("raven.update_flow.Preparation") as task:
            self.prefs.set_option("update_skipped_version", self.info.version)
            self.flow.available(self.info)
            self.prefs.set_option("update_skipped_version", "")
            for mode in ("notify", "manual"):
                combo.setCurrentIndex(combo.findData(mode))
                self.flow.available(self.info)
                self.assertEqual(Preferences(self.root / "prefs.json").options["update_mode"], mode)
            task.assert_not_called()
        with patch.object(self.flow.checker, "check") as check:
            self.flow.automatic_check()
            check.assert_not_called()

    def test_game_deferral_and_cancellation(self):
        with patch("raven.update_flow.playing", return_value=True), patch.object(self.flow.checker, "check") as check:
            self.flow.automatic_check()
            check.assert_not_called()
            self.assertTrue(self.flow.background.isActive())
            task = Preparation(self.info, self.root)
            task.stop.wait = Mock(side_effect=lambda _: task.stop.set())
            with self.assertRaises(UpdateError):
                task.checkpoint()
            self.assertTrue(task.paused)
        self.flow.background.stop()

    def test_interrupted_download_rechecks_next_launch(self):
        self.prefs.options["update_last_check_at"] = 1234.0
        task = self.flow.task = Mock()
        task.events.get_nowait.side_effect = Empty
        with patch("raven.update_flow.launch_prepared") as launch:
            self.flow.shutdown(True)
            launch.assert_not_called()
            task.stop.set.assert_called_once()
        self.assertEqual(Preferences(self.root / "prefs.json").options["update_last_check_at"], 0.0)

    def test_session_end_never_installs(self):
        self.flow.task = Mock()
        self.flow.ready = self.root / "job.json"
        self.flow.end_session()
        with patch("raven.update_flow.launch_prepared") as launch:
            self.flow.shutdown(True)
            launch.assert_not_called()

    def test_manual_check_does_not_interrupt_game(self):
        self.flow.manual = True
        with patch("raven.update_flow.playing", return_value=True), patch("raven.update_flow.MessageDialog") as dialog:
            self.flow.available(self.info)
            dialog.assert_not_called()
            self.assertIsNone(self.flow.task)

    def test_uninstall_does_not_install(self):
        self.flow.task = Mock()
        self.flow.ready = self.root / "job.json"
        with patch("raven.update_flow.launch_prepared") as launch:
            self.flow.shutdown(False)
            launch.assert_not_called()

    def test_unexpected_download_never_auto_installs(self):
        self.assertTrue(supported(self.info))
        self.assertFalse(supported(UpdateInfo("0.1.0b3", "", (), download_url="https://github.com/other",
                                              download_size=1024, sha256="f"*64)))
