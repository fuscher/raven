import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from raven.updater import (UPDATE_MARKER_NAME, UpdateError, confirm_update,
                           download_and_verify, extract_package, replace_installation,
                           finalize_update, rollback_pending_update, run_worker, validate_executable)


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

    def test_worker_swaps_verified_package(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            install = root / "RAVEN"
            install.mkdir()
            (install / "old.txt").write_text("old", encoding="utf-8")
            package = self.make_zip(root, {"RAVEN/new.txt": "new", "RAVEN/RAVEN.exe": "MZstub"})
            source = root / "release.zip"
            package.rename(source)
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            job = root / "job.json"
            helper = root / "helper"
            helper.mkdir()
            job.write_text(json.dumps({
                "url": source.as_uri(),
                "sha256": digest,
                "install_dir": str(install),
                "parent_pid": 0,
                "helper_root": str(helper),
                "executable": "RAVEN.exe",
            }), encoding="utf-8")
            class FakeProcess:
                def __init__(self, args, **kwargs):
                    confirm_update(Path(args[2]))

                def poll(self):
                    return None

            with patch("raven.updater.subprocess.Popen", FakeProcess), \
                    patch("raven.updater.STARTUP_STABILITY_SECONDS", 0):
                self.assertEqual(run_worker(job), 0)
            self.assertEqual((install / "new.txt").read_text(encoding="utf-8"), "new")
            self.assertFalse((install / "old.txt").exists())
            self.assertEqual(len(list(root.glob(".RAVEN.backup-*"))), 0)

    def test_confirm_keeps_backup_until_finalize(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            install = root / "RAVEN"
            backup = root / ".RAVEN.backup-test"
            helper = root / "helper"
            install.mkdir()
            backup.mkdir()
            helper.mkdir()
            marker = install / UPDATE_MARKER_NAME
            marker.write_text(json.dumps({
                "install_dir": str(install),
                "backup_dir": str(backup),
                "helper_root": str(helper),
                "executable": "RAVEN.exe",
            }), encoding="utf-8")
            confirm_update(marker)
            self.assertTrue(marker.exists())
            self.assertTrue(backup.exists())
            finalize_update(marker)
            self.assertFalse(marker.exists())
            self.assertFalse(backup.exists())

    def test_pending_update_rolls_back_and_removes_marker(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            install = root / "RAVEN"
            backup = root / ".RAVEN.backup-test"
            install.mkdir()
            backup.mkdir()
            (install / "new.txt").write_text("new", encoding="utf-8")
            (backup / "old.txt").write_text("old", encoding="utf-8")
            marker = install / UPDATE_MARKER_NAME
            marker.write_text(json.dumps({
                "install_dir": str(install),
                "backup_dir": str(backup),
                "helper_root": str(root / "helper"),
                "executable": "RAVEN.exe",
            }), encoding="utf-8")
            self.assertTrue(rollback_pending_update(marker))
            self.assertEqual((install / "old.txt").read_text(encoding="utf-8"), "old")
            self.assertFalse(marker.exists())

    def test_worker_rolls_back_when_new_process_cannot_start(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            install = root / "RAVEN"
            install.mkdir()
            (install / "old.txt").write_text("old", encoding="utf-8")
            package = self.make_zip(root, {"RAVEN/new.txt": "new", "RAVEN/RAVEN.exe": "stub"})
            source = root / "release.zip"
            package.rename(source)
            helper = root / "helper"
            helper.mkdir()
            job = root / "job.json"
            job.write_text(json.dumps({
                "url": source.as_uri(),
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "install_dir": str(install),
                "parent_pid": 0,
                "helper_root": str(helper),
                "executable": "RAVEN.exe",
            }), encoding="utf-8")
            with patch("raven.updater.subprocess.Popen", side_effect=OSError("cannot start")):
                self.assertEqual(run_worker(job), 1)
            self.assertEqual((install / "old.txt").read_text(encoding="utf-8"), "old")
            self.assertFalse((install / "new.txt").exists())
