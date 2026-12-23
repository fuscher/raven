import hashlib
import json
import os
import shutil
from types import SimpleNamespace
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from raven.portable import make_inventory, read_inventory
from raven.updater import (
    UpdateError, _process_exists, confirm_update, download_and_verify, extract_package,
    finalize_update, portable_install, prepare_update, recover_pending_update, replace_installation,
    run_worker, validate_executable, wait_for_update,
)


class UpdaterTests(unittest.TestCase):
    def make_zip(self, root: Path, files: dict[str, str]) -> Path:
        package = root / "package.zip"
        with zipfile.ZipFile(package, "w") as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        return package

    def test_download_and_verify_rejects_wrong_digest(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.zip"
            source.write_bytes(b"package")
            destination = Path(folder) / "download.zip"
            with self.assertRaises(UpdateError):
                download_and_verify(source.as_uri(), destination, "0" * 64)
            self.assertFalse(destination.exists())

    def test_extract_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as folder:
            package = self.make_zip(Path(folder), {"../escape.txt": "bad"})
            with self.assertRaises(UpdateError):
                extract_package(package, Path(folder) / "staging")
            self.assertFalse((Path(folder).parent / "escape.txt").exists())

    def test_validate_executable_rejects_non_pe_file(self):
        with tempfile.TemporaryDirectory() as folder:
            executable = Path(folder) / "RAVEN.exe"
            executable.write_bytes(b"invalid")
            with self.assertRaises(UpdateError):
                validate_executable(executable)

    def test_replace_rolls_back_when_staged_directory_is_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            install = root / "RAVEN"
            install.mkdir()
            (install / "old.txt").write_text("old", encoding="utf-8")
            with self.assertRaises(UpdateError):
                replace_installation(root / "missing", install, root / "backup")
            self.assertEqual((install / "old.txt").read_text(encoding="utf-8"), "old")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.install = self.root / "RAVEN"
        self.stage = self.root / "incoming"
        self.backup = self.root / ".RAVEN.backup-test"
        for folder, version in ((self.install, "old"), (self.stage, "new")):
            internal = folder / "_internal"
            (internal / "PySide6").mkdir(parents=True)
            (folder / "RAVEN.exe").write_bytes(b"MZ" + version.encode())
            (internal / "PySide6/Qt6Core.dll").write_text(version)
            (internal / (version + ".txt")).write_text(version)
            make_inventory(folder, version)
        self.notes = self.install / "my-notes.txt"
        self.notes.write_text("user")
        self.custom = self.install / "_internal/PySide6/my-custom.bin"
        self.custom.write_bytes(b"custom")

    def assert_personal_files(self):
        self.assertEqual(self.notes.read_text(), "user")
        self.assertEqual(self.custom.read_bytes(), b"custom")

    def make_release(self):
        release = self.root / "release.zip"
        with zipfile.ZipFile(release, "w") as archive:
            for file in self.stage.rglob("*"):
                if file.is_file():
                    archive.write(file, "RAVEN/" + file.relative_to(self.stage).as_posix())
        return release

    def run_job(self, process):
        release = self.make_release()
        job = self.root / "job.json"
        job.write_text(json.dumps({
            "url": release.as_uri(), "sha256": hashlib.sha256(release.read_bytes()).hexdigest(),
            "install_dir": str(self.install), "parent_pid": 0, "executable": "RAVEN.exe",
        }), encoding="utf8")
        with patch("raven.updater.subprocess.Popen", side_effect=process), patch("raven.updater.STARTUP_STABILITY_SECONDS", .01):
            return run_worker(job)

    def prepared_job(self):
        release = self.make_release()
        info = SimpleNamespace(version="new", download_url=release.as_uri(),
                               download_size=release.stat().st_size,
                               sha256=hashlib.sha256(release.read_bytes()).hexdigest())
        progress = []
        job = prepare_update(info, self.install, progress.append, lambda: None)
        self.addCleanup(shutil.rmtree, job.parent, True)
        self.assertEqual(progress[-1], info.download_size)
        self.assertEqual((self.install / "RAVEN.exe").read_bytes(), b"MZold")
        self.assertFalse((job.parent / "app/my-notes.txt").exists())
        data = json.loads(job.read_text())
        data["parent_pid"] = 0
        job.write_text(json.dumps(data))
        return job

    def test_relaunch_waits_for_live_updater(self):
        marker = replace_installation(self.stage, self.install, self.backup, worker_pid=os.getpid())

        def rollback_marker(_):
            self.assertTrue(marker.exists())
            recover_pending_update(self.install)

        with patch("raven.updater.time.sleep", side_effect=rollback_marker) as wait:
            self.assertTrue(wait_for_update(self.install))
            wait.assert_called_once()
        self.assert_personal_files()

    def test_exit_installs_without_reopening(self):
        job = self.prepared_job()
        with patch("raven.updater.subprocess.run") as probe:
            probe.return_value.returncode = 0
            self.assertEqual(run_worker(job), 0)
            self.assertEqual(probe.call_args.args[0][1:], ["--update-probe", "new"])
            self.assertEqual(probe.call_args.kwargs["env"]["QT_QPA_PLATFORM"], "offscreen")
        self.assertFalse((self.install / "_internal/old.txt").exists())
        self.assertEqual((self.install / "RAVEN.exe").read_bytes(), b"MZnew")
        self.assert_personal_files()

    def test_failed_hidden_probe_restores_old_files(self):
        job = self.prepared_job()
        with patch("raven.updater.subprocess.run") as probe:
            probe.return_value.returncode = 1
            self.assertEqual(run_worker(job), 1)
        self.assertEqual((self.install / "RAVEN.exe").read_bytes(), b"MZold")
        read_inventory(self.install)
        self.assert_personal_files()

    def test_staged_tampering_prevents_install(self):
        job = self.prepared_job()
        (job.parent / "prepared/RAVEN/RAVEN.exe").write_bytes(b"MZchanged")
        self.assertEqual(run_worker(job), 1)
        read_inventory(self.install)
        self.assert_personal_files()

    def test_wrong_size_removes_partial(self):
        release = self.make_release()
        target = self.root / "copy.zip"
        with self.assertRaises(UpdateError):
            download_and_verify(release.as_uri(), target, hashlib.sha256(release.read_bytes()).hexdigest(),
                                expected_size=release.stat().st_size + 1)
        self.assertFalse(target.exists())

    def test_worker_swaps_verified_package(self):
        class Started:
            def __init__(self, args, **kwargs):
                confirm_update(Path(args[2]))

            def poll(self):
                return None

        self.assertEqual(self.run_job(Started), 0)
        self.assert_personal_files()
        self.assertEqual(read_inventory(self.install), read_inventory(self.stage))
        self.assertFalse((self.install / "_internal/old.txt").exists())
        self.assertFalse(list(self.root.glob(".RAVEN.backup-*")))

    def test_confirm_keeps_backup_until_finalize(self):
        marker = replace_installation(self.stage, self.install, self.backup)
        confirm_update(marker)
        self.assertTrue(self.backup.exists())
        finalize_update(marker)
        self.assertFalse(marker.exists())
        self.assertFalse(self.backup.exists())
        self.assert_personal_files()

    def test_pending_update_rolls_back_and_removes_marker(self):
        marker = replace_installation(self.stage, self.install, self.backup)
        self.assertTrue(recover_pending_update(self.install))
        self.assertFalse(marker.exists())
        self.assertEqual((self.install / "RAVEN.exe").read_bytes(), b"MZold")
        self.assertFalse((self.install / "_internal/new.txt").exists())
        self.assert_personal_files()

    def test_worker_rolls_back_when_new_process_cannot_start(self):
        old = read_inventory(self.install)
        self.assertEqual(self.run_job(OSError("cannot start")), 1)
        self.assertEqual(read_inventory(self.install), old)
        self.assert_personal_files()

    def test_worker_rolls_back_on_crash_after_confirm(self):
        class Crashed:
            def __init__(self, args, **kwargs):
                confirm_update(Path(args[2]))

            def poll(self):
                return 1

        old = read_inventory(self.install)
        self.assertEqual(self.run_job(Crashed), 1)
        self.assertEqual(read_inventory(self.install), old)
        self.assert_personal_files()

    def test_new_filename_collision_refuses_update(self):
        conflict = self.install / "_internal/new.txt"
        conflict.write_bytes(b"mine")
        with self.assertRaises(UpdateError):
            replace_installation(self.stage, self.install, self.backup)
        self.assertEqual(conflict.read_bytes(), b"mine")
        self.assertFalse(self.backup.exists())
        self.assert_personal_files()

    def test_modified_library_is_preserved(self):
        dll = self.install / "_internal/PySide6/Qt6Core.dll"
        dll.write_bytes(b"my Qt")
        with self.assertRaises(UpdateError):
            replace_installation(self.stage, self.install, self.backup)
        self.assertEqual(dll.read_bytes(), b"my Qt")

    def test_unmanaged_and_single_file_use_manual_download(self):
        exe = self.install / "RAVEN.exe"
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(exe)), \
                patch("raven.updater.subprocess.Popen") as spawn:
            for bundle in (self.root / "_MEI123", self.install / "_internal"):
                with patch.object(sys, "_MEIPASS", str(bundle), create=True):
                    self.assertIsNone(portable_install())
                (self.install / "_internal/raven-files.json").unlink(missing_ok=True)
            spawn.assert_not_called()

    def test_interrupted_file_move_rolls_back(self):
        real = Path.rename
        old = read_inventory(self.install)

        def fail(source, dest):
            if source == self.stage / "RAVEN.exe":
                raise OSError("locked")
            return real(source, dest)

        with patch.object(Path, "rename", fail), self.assertRaises(UpdateError):
            replace_installation(self.stage, self.install, self.backup)
        self.assertEqual(read_inventory(self.install), old)
        self.assert_personal_files()

    def test_wait_does_not_terminate_parent(self):
        self.assertTrue(_process_exists(os.getpid()))
