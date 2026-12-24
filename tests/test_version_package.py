"""Cross-language update handoff tests, using isolated miniature Windows builds."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from raven import __version__
from raven.portable import EXE, INVENTORY, digest, make_inventory, UpdateError
from raven.update_checker import UpdateInfo
from raven.version_package import prepare_update, launch_prepared

LAUNCHER = Path(__file__).resolve().parents[1] / "native-launcher/target/release/raven-launcher.exe"


class VersionPackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "versions" / __version__
        self.new = "9.0.0b1"
        self.stage = self.root / "source/RAVEN"
        for folder, version in ((self.base, __version__), (self.stage, self.new)):
            (folder / "_internal/PySide6").mkdir(parents=True)
            (folder / "_internal/PySide6/Qt6Core.dll").write_bytes(b"qt")
            (folder / EXE).write_bytes(b"MZplaceholder")
            make_inventory(folder, version)

    def prepare(self):
        archive = Path(shutil.make_archive(str(self.root / "update"), "zip", self.stage.parent, "RAVEN"))
        info = UpdateInfo(self.new, "", (), download_url=archive.as_uri(),
                          download_size=archive.stat().st_size, sha256=digest(archive))
        return prepare_update(info, self.root, lambda _: None, lambda: None)

    def test_handoff_on_exit_only(self):
        job = self.prepare()
        ready = self.root / "staging/ready"
        self.assertFalse(ready.exists())
        self.assertTrue(launch_prepared(job, restart=True))
        self.assertTrue((ready / "restart").exists())
        self.assertEqual(json.loads((ready / "job.json").read_text())["inventory"],
                         digest(self.stage / INVENTORY))
        self.assertFalse((self.root / "versions" / self.new).exists())
        self.assertFalse((ready / "package.zip").exists())

    def test_bad_package_never_published(self):
        (self.stage / "extra").touch()
        with self.assertRaises(UpdateError):
            self.prepare()
        self.assertFalse(list((self.root / "staging").iterdir()))

    @unittest.skipUnless(os.name == "nt" and LAUNCHER.exists() and shutil.which("rustc"), "build Rust launcher first")
    def test_real_launcher_transaction(self):
        source = self.root / "stub.rs"
        source.write_text(r"""
use std::{env,fs,thread,time::Duration};
fn main() {
    if env::args().nth(1).as_deref()==Some("--update-probe") {
        if env::var_os("FAIL_PROBE").is_some() {std::process::exit(1)}
        return;
    }
    if let Ok(job)=env::var("PUBLISH_JOB") {
        fs::rename(job, "../../staging/ready").unwrap();
    }
    if let Ok(v)=env::var("RAVEN_TRIAL") {
        if env::var_os("FAIL_TRIAL").is_some() {std::process::exit(1)}
        fs::write("../../.started",v).unwrap();
        thread::sleep(Duration::from_secs(4));
    }
}
""", encoding="utf8")
        subprocess.run(["rustc", str(source), "-o", str(self.root / "stub.exe")], check=True)
        shutil.copy2(self.root / "stub.exe", self.base / EXE)
        shutil.copy2(self.base / EXE, self.stage / EXE)
        make_inventory(self.base, __version__)
        make_inventory(self.stage, self.new)
        launcher = self.root / EXE
        shutil.copy2(LAUNCHER, launcher)
        state = self.root / "current.json"
        state.write_text(json.dumps({"current": __version__}))
        personal = self.base / "personal.txt"
        personal.write_text("keep")

        def run(*args):
            subprocess.run([str(launcher), *args], check=True, timeout=45)
            return json.loads(state.read_text()) if state.exists() else None

        for failure in ("FAIL_PROBE", "FAIL_TRIAL"):
            self.assertTrue(launch_prepared(self.prepare()))
            with patch.dict(os.environ, {failure: "1"}):
                self.assertEqual(run()["current"], __version__)
        job = self.prepare()
        (job.parent / "prepared/RAVEN" / EXE).write_bytes(b"MZtampered")
        self.assertTrue(launch_prepared(job))
        self.assertEqual(run()["current"], __version__)
        self.assertTrue(launch_prepared(self.prepare(), restart=True))
        self.assertEqual(run(), {"current": self.new, "previous": __version__, "pending": False})
        self.assertEqual(run("--rollback")["current"], __version__)
        job = self.prepare()
        # Keep the fixture outside staging until the application simulates exit.
        fixture = job.parent.rename(self.root / "fixture")
        with patch.dict(os.environ, {"PUBLISH_JOB": str(fixture)}):
            self.assertEqual(run(), {"current": self.new, "previous": __version__, "pending": True})
        self.assertEqual(run()["pending"], False)
        personal.unlink()
        self.assertEqual(run("--install", __version__)["current"], self.new)
        personal.write_text("keep")
        run("--cleanup")
        self.assertEqual(personal.read_text(), "keep")
        self.assertFalse((self.base / EXE).exists())
