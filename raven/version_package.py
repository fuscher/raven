"""Prepare a version beside the running application. Only Rust activates it."""
import json
import os
import shutil
import sys
import uuid
from pathlib import Path

from . import __version__
from .portable import EXE, INVENTORY, UpdateError, digest, read_inventory
from .update_checker import compare_versions
from .updater import download_and_verify, extract_package, validate_executable


def portable_install():
    """Recognize both distributions, only when supervised by the launcher."""
    if not getattr(sys, "frozen", False) or os.getenv("RAVEN_LAUNCHER") != "1":
        return None
    exe = Path(sys.executable).resolve()
    root = exe.parents[2] if len(exe.parents) >= 3 else None
    if (root and exe == root / "versions" / __version__ / EXE
            and Path(getattr(sys, "_MEIPASS", "")).resolve() == exe.parent / "_internal"
            and (root / EXE).is_file() and (exe.parent / INVENTORY).is_file()):
        return root
    return None


def confirm_launch():
    if os.getenv("RAVEN_TRIAL") == __version__ and (root := portable_install()):
        try:
            with (root / ".started").open("x", encoding="ascii") as marker:
                marker.write(__version__)
        except OSError:
            pass


def prepare_update(info, install_dir, progress, checkpoint):
    if compare_versions(info.version, __version__) <= 0:
        raise UpdateError("更新包版本过低")
    checkpoint()
    read_inventory(install_dir / "versions" / __version__, checkpoint=checkpoint)
    staging = install_dir / "staging"
    staging.mkdir(exist_ok=True)
    if staging.is_symlink() or staging.is_junction():
        raise UpdateError("临时目录不能是链接")
    work = staging / ("job-" + uuid.uuid4().hex)
    work.mkdir()
    try:
        package = download_and_verify(info.download_url, work / "package.zip", info.sha256,
                                      expected_size=info.download_size, progress=progress, checkpoint=checkpoint)
        staged = extract_package(package, work / "prepared", checkpoint=checkpoint)
        package.unlink()
        if staged != work / "prepared" / "RAVEN":
            raise UpdateError("版本包目录不符")
        validate_executable(staged / EXE)
        read_inventory(staged, exact=True, checkpoint=checkpoint)
        if json.loads((staged / INVENTORY).read_text(encoding="utf8"))["version"] != info.version:
            raise UpdateError("版本包与更新清单不符")
        job = work / "job.json"
        job.write_text(json.dumps(dict(base=__version__, version=info.version,
                                       inventory=digest(staged / INVENTORY))), encoding="utf8")
        return job
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


def launch_prepared(job_path, restart=False):
    """Publish the entire verified job in one same-volume rename on exit."""
    try:
        if restart:
            (job_path.parent / "restart").touch()
        job_path.parent.rename(job_path.parent.parent / "ready")
        return True
    except OSError:
        return False
