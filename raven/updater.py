"""Transactional updater worker used by frozen portable builds.

A temporary worker updates only inventoried files. User files stay in place.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.request
import urllib.error
import zipfile
from pathlib import Path

from .portable import EXE, INVENTORY, UpdateError, check_entries, digest, managed_path, read_inventory

MAX_PACKAGE_BYTES = 1024 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024
STARTUP_CONFIRM_TIMEOUT = 30
STARTUP_STABILITY_SECONDS = 3
UPDATE_MARKER_NAME = ".raven-update-pending.json"


def _safe_member_path(root: Path, name: str) -> Path:
    if not name or "\x00" in name:
        raise UpdateError("更新包包含无效路径")
    path = Path(name)
    if path.anchor or ":" in name or any(part == ".." for part in path.parts):
        raise UpdateError("更新包包含越界路径")
    destination = (root / path).resolve()
    if destination != root and root not in destination.parents:
        raise UpdateError("更新包包含越界路径")
    return destination


def download_and_verify(url: str, destination: Path, expected_sha256: str, *,
                        expected_size=None, progress=None, checkpoint=None) -> Path:
    """Download one package and verify its complete SHA-256 digest."""
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
        raise UpdateError("更新清单缺少有效 SHA-256")
    try:
        int(expected_sha256, 16)
    except ValueError as error:
        raise UpdateError("更新清单包含无效 SHA-256") from error
    request = urllib.request.Request(url, headers={"User-Agent": "RAVEN-updater"})
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=30) as response, destination.open("wb") as output:
            while True:
                if checkpoint:
                    checkpoint()
                chunk = response.read(128 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_PACKAGE_BYTES or (expected_size and total > expected_size):
                    raise UpdateError("更新包超过大小限制")
                digest.update(chunk)
                output.write(chunk)
                if progress:
                    progress(total)
    except UpdateError:
        destination.unlink(missing_ok=True)
        raise
    except (OSError, urllib.error.URLError) as error:
        destination.unlink(missing_ok=True)
        raise UpdateError(f"下载更新包失败：{error}") from error
    if expected_size is not None and total != expected_size:
        destination.unlink(missing_ok=True)
        raise UpdateError("更新包大小与清单不一致")
    if digest.hexdigest().lower() != expected_sha256.lower():
        destination.unlink(missing_ok=True)
        raise UpdateError("更新包 SHA-256 校验失败")
    return destination


def extract_package(package: Path, staging: Path, *, checkpoint=None) -> Path:
    """Safely extract a ZIP and return the directory containing the app files."""
    staging.mkdir(parents=True, exist_ok=True)
    root = staging.resolve()
    try:
        with zipfile.ZipFile(package) as archive:
            if sum(m.file_size for m in archive.infolist()) > MAX_PACKAGE_BYTES:
                raise UpdateError("解压内容超过大小限制")
            for member in archive.infolist():
                destination = _safe_member_path(root, member.filename)
                mode = (member.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise UpdateError("更新包不允许包含符号链接")
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, destination.open("xb") as output:
                    while chunk := source.read(CHUNK_SIZE):
                        if checkpoint:
                            checkpoint()
                        output.write(chunk)
    except (OSError, zipfile.BadZipFile) as error:
        raise UpdateError(f"更新包解压失败：{error}") from error
    children = list(root.iterdir())
    if len(children) == 1 and children[0].is_dir():
        return children[0]
    return root


def validate_executable(path: Path) -> None:
    """Reject a package whose declared Windows entry point is not a PE file."""
    try:
        with Path(path).open("rb") as executable:
            header = executable.read(2)
    except OSError as error:
        raise UpdateError("更新包缺少可读取的启动程序") from error
    if header != b"MZ":
        raise UpdateError("更新包的启动程序不是有效 Windows EXE")


def replace_installation(staged_app: Path, install_dir: Path, backup_dir: Path, *, worker_pid=0) -> Path:
    """Move only verified application files. Never swap or remove the install directory."""
    install_dir = install_dir.resolve()
    backup_dir = backup_dir.resolve()
    marker = install_dir / UPDATE_MARKER_NAME
    if backup_dir.parent != install_dir.parent or not backup_dir.name.startswith(f".{install_dir.name}.backup-"):
        raise UpdateError("无效备份位置")
    if marker.exists() or backup_dir.exists():
        raise UpdateError("上次更新尚未清理")
    old = read_inventory(install_dir)
    new = read_inventory(staged_app, exact=True)
    for name in new:
        target = managed_path(install_dir, name)
        if name not in old and target.exists():
            raise UpdateError(f"更新会覆盖现有文件，请手动更新：{name}")
    backup_dir.mkdir()
    try:
        with marker.open("x", encoding="utf8") as f:
            json.dump({"backup": backup_dir.name, "old": old, "new": new, "worker_pid": worker_pid}, f)
        # Keep the old executable in place until the remaining files are ready.
        for name in sorted(old.keys() | new.keys(), key=lambda n: n == EXE):
            if old.get(name) == new.get(name):
                continue
            target = managed_path(install_dir, name)
            if name in old:
                if digest(target) != old[name]:
                    raise UpdateError(f"更新期间文件已改变：{name}")
                saved = backup_dir / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                target.rename(saved)
            if name in new:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    raise UpdateError(f"文件冲突：{name}")
                (staged_app / name).rename(target)
    except (OSError, UpdateError) as error:
        if marker.is_file() and not marker.is_symlink():
            rollback_pending_update(marker)
        raise UpdateError(f"替换程序文件失败：{error}") from error
    return marker


def _load_marker(marker_path: Path) -> dict:
    try:
        if marker_path.name != UPDATE_MARKER_NAME or marker_path.is_symlink():
            raise ValueError
        install = marker_path.parent.resolve()
        marker = json.loads(marker_path.read_text(encoding="utf8"))
        backup = install.parent / marker["backup"]
        if (backup.parent != install.parent or not backup.name.startswith(f".{install.name}.backup-")
                or backup.resolve() != backup or not backup.is_dir()):
            raise ValueError
        for key in ("old", "new"):
            check_entries(install, marker[key])
            if INVENTORY not in marker[key]:
                raise ValueError
        return marker
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise UpdateError("更新确认标记无效") from error


def _remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _schedule_helper_cleanup(path: Path) -> None:
    """Remove a temporary helper after the worker executable has exited."""
    path = Path(path).resolve()
    if (path.parent != Path(tempfile.gettempdir()).resolve()
            or not re.fullmatch(r"raven-update-[a-z0-9_]{8}", path.name)
            or Path(sys.executable).resolve().parent != path / "app"):
        return
    try:
        if os.name == "nt":
            script = path.parent / f"raven-cleanup-{uuid.uuid4().hex}.cmd"
            quoted = "%~dp0" + path.name
            script.write_text(
                "@echo off\n"
                "set /a retries=0\n"
                ":retry\n"
                "set /a retries+=1\n"
                f'rmdir /s /q "{quoted}" >nul 2>&1\n'
                f'if exist "{quoted}" if %retries% LSS 30 (ping -n 2 127.0.0.1 >nul & goto retry)\n'
                'del "%~f0" >nul 2>&1\n',
                encoding="ascii",
            )
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
            subprocess.Popen(["cmd.exe", "/d", "/c", script.name], cwd=str(path.parent),
                             close_fds=True, creationflags=flags | subprocess.CREATE_NO_WINDOW)
        else:
            subprocess.Popen(["/bin/sh", "-c", 'sleep 1; rm -rf -- "$1"', "cleanup", str(path)], close_fds=True)
    except OSError:
        pass


def _finish_transaction(marker_path, marker):
    # Only delete known backup copies. Unexpected files in the backup survive.
    backup = marker_path.parent.parent / marker["backup"]
    marker_path.unlink()
    for name, value in marker["old"].items():
        saved = managed_path(backup, name)
        if saved.is_file() and digest(saved) == value:
            saved.unlink()
    for folder in sorted(backup.rglob("*"), reverse=True):
        if folder.is_dir() and not folder.is_symlink():
            try:
                folder.rmdir()
            except OSError:
                pass
    try:
        backup.rmdir()
    except OSError:
        pass


def rollback_pending_update(marker_path: Path) -> bool:
    marker = _load_marker(marker_path)
    install = marker_path.parent
    backup = install.parent / marker["backup"]
    old, new = marker["old"], marker["new"]
    for name in old.keys() | new.keys():
        target = managed_path(install, name)
        saved = managed_path(backup, name)
        if name in old and not saved.exists():
            continue  # not moved yet, or already restored
        if name in old and digest(saved) != old[name]:
            raise UpdateError(f"备份文件异常：{name}")
        if target.exists() and (name not in new or digest(target) != new[name]):
            raise UpdateError(f"文件已被修改，已保留备份：{name}")
        if name in old:
            os.replace(saved, target)
        elif target.exists():
            target.unlink()
    _finish_transaction(marker_path, marker)
    return True


def confirm_update(marker_path: Path) -> None:
    marker = _load_marker(marker_path)
    marker["confirmed"] = True
    with tempfile.NamedTemporaryFile(dir=marker_path.parent, mode="w", encoding="utf8", delete=False) as tmp:
        json.dump(marker, tmp)
    os.replace(tmp.name, marker_path)


def finalize_update(marker_path: Path) -> bool:
    marker = _load_marker(marker_path)
    if not marker.get("confirmed"):
        raise UpdateError("更新尚未确认")
    _finish_transaction(marker_path, marker)
    return True


def wait_for_update(install_dir: Path) -> bool:
    """A quick relaunch must never recover a transaction still owned by a live worker."""
    marker = Path(install_dir).resolve() / UPDATE_MARKER_NAME
    deadline = time.monotonic() + STARTUP_CONFIRM_TIMEOUT + 5
    while marker.is_file():
        try:
            data = json.loads(marker.read_text(encoding="utf8"))
            pid = data.get("worker_pid", 0) if isinstance(data, dict) else 0
            if type(pid) is not int or not _process_exists(pid):
                return True
        except (ValueError, OSError):
            pass  # The worker may still be writing the initial marker.
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
    return True


def recover_pending_update(install_dir: Path) -> bool:
    marker = Path(install_dir).resolve() / UPDATE_MARKER_NAME
    if not marker.is_file():
        return False
    if _load_marker(marker).get("confirmed"):
        return finalize_update(marker)
    return rollback_pending_update(marker)


def _process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        # os.kill(pid, 0) can terminate a Windows process.
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() != 87
        try:
            return kernel.WaitForSingleObject(handle, 0) != 0
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


def run_worker(job_path: Path) -> int:
    """Apply a verified package and wait for the updated application to stabilize."""
    job_path = Path(job_path)
    package = None
    helper_root = job_path.parent
    marker = None
    staging = None
    job = {}
    try:
        job = json.loads(job_path.read_text(encoding="utf-8"))
        install_dir = Path(job["install_dir"]).resolve()
        parent_pid = int(job.get("parent_pid", 0))
        read_inventory(install_dir)
        if "prepared" not in job:
            package = download_and_verify(job["url"], helper_root / "package.zip", job["sha256"])
        deadline = time.monotonic() + 60
        while _process_exists(parent_pid) and time.monotonic() < deadline:
            time.sleep(0.25)
        if _process_exists(parent_pid):
            raise UpdateError("RAVEN 主进程未能退出")
        if (install_dir / UPDATE_MARKER_NAME).exists():
            raise UpdateError("已有更新正在处理")
        if package is None:
            staged_app = helper_root / "prepared" / "RAVEN"
            if staged_app.resolve() != staged_app or digest(staged_app / INVENTORY) != job["prepared"]:
                raise UpdateError("待安装文件的清单已改变")
            # Renames must stay on one volume, even when TEMP is on C:.
            if staged_app.stat().st_dev != install_dir.stat().st_dev:
                read_inventory(staged_app, exact=True)
                staging = Path(tempfile.mkdtemp(dir=install_dir.parent, prefix=".raven-stage-"))
                staged_app = shutil.copytree(staged_app, staging / "RAVEN")
        else:
            staging = Path(tempfile.mkdtemp(dir=install_dir.parent, prefix=".raven-stage-"))
            staged_app = extract_package(package, staging)
        executable = str(job.get("executable", Path(sys.executable).name))
        if executable != EXE:
            raise UpdateError("更新程序名不符")
        staged_executable = staged_app / executable
        if not staged_executable.is_file():
            raise UpdateError("更新包缺少启动程序")
        validate_executable(staged_executable)
        backup = install_dir.parent / f".{install_dir.name}.backup-{uuid.uuid4().hex}"
        marker = replace_installation(staged_app, install_dir, backup, worker_pid=os.getpid())
        new_executable = install_dir / executable
        if not new_executable.is_file():
            raise UpdateError("更新包缺少启动程序")
        if job.get("quiet"):
            # A normal exit must never reopen the window, register shortcuts or fetch data.
            probe = subprocess.run(
                [str(new_executable), "--update-probe", job["version"]],
                cwd=str(install_dir), env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=STARTUP_CONFIRM_TIMEOUT, close_fds=True,
            )
            if probe.returncode:
                raise UpdateError("更新自检失败")
            confirm_update(marker)
            finalize_update(marker)
            return 0
        process = subprocess.Popen([str(new_executable), "--update-confirm", str(marker)],
                                   cwd=str(install_dir), close_fds=True)
        deadline = time.monotonic() + STARTUP_CONFIRM_TIMEOUT
        while marker.exists() and not _load_marker(marker).get("confirmed") and time.monotonic() < deadline:
            if process.poll() is not None:
                break
            time.sleep(0.25)
        if not marker.exists() or not _load_marker(marker).get("confirmed"):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            rollback_pending_update(marker)
            raise UpdateError("新版本启动失败，已恢复旧版本")
        stable_deadline = time.monotonic() + STARTUP_STABILITY_SECONDS
        while time.monotonic() < stable_deadline:
            if process.poll() is not None:
                rollback_pending_update(marker)
                raise UpdateError("新版本启动后退出，已恢复旧版本")
            time.sleep(0.25)
        finalize_update(marker)
        return 0
    except (KeyError, TypeError, ValueError, OSError, UpdateError, subprocess.TimeoutExpired):
        if marker is not None and Path(marker).is_file():
            try:
                rollback_pending_update(Path(marker))
            except (UpdateError, OSError):
                pass  # Leave the marker and backup for startup recovery.
        return 1
    finally:
        if package is not None:
            Path(package).unlink(missing_ok=True)
        if staging is not None:
            _remove_path(staging)
        _schedule_helper_cleanup(helper_root)


def portable_install():
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    root = exe.parent
    if (exe.name == EXE and Path(getattr(sys, "_MEIPASS", "")).resolve() == root / "_internal"
            and (root / INVENTORY).is_file() and not (root / UPDATE_MARKER_NAME).exists()):
        return root
    return None


def prepare_update(info, install_dir, progress, checkpoint):
    """Stage and verify while the application remains usable. No installed file is changed."""
    checkpoint()
    files = read_inventory(install_dir, checkpoint=checkpoint)
    helper = Path(tempfile.mkdtemp(prefix="raven-update-")).resolve()
    try:
        package = download_and_verify(info.download_url, helper / "package.zip", info.sha256,
                                      expected_size=info.download_size, progress=progress, checkpoint=checkpoint)
        checkpoint()
        staged = extract_package(package, helper / "prepared", checkpoint=checkpoint)
        if staged != helper / "prepared" / "RAVEN":
            raise UpdateError("更新包目录不符")
        package.unlink()
        validate_executable(staged / EXE)
        read_inventory(staged, exact=True, checkpoint=checkpoint)
        if json.loads((staged / INVENTORY).read_text(encoding="utf8"))["version"] != info.version:
            raise UpdateError("更新包版本与清单不一致")
        for name in files:
            checkpoint()
            target = helper / "app" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(install_dir / name, target)
        read_inventory(helper / "app", exact=True, checkpoint=checkpoint)
        job = {"install_dir": str(install_dir), "parent_pid": os.getpid(), "executable": EXE,
               "prepared": digest(staged / INVENTORY), "version": info.version, "quiet": True}
        path = helper / "job.json"
        path.write_text(json.dumps(job), encoding="utf8")
        return path
    except Exception:
        shutil.rmtree(helper, ignore_errors=True)
        raise


def launch_prepared(job_path, restart=False):
    """Hand off an already verified local payload without network or bulk I/O."""
    helper = job_path.parent
    app = helper / "app"
    try:
        if restart:
            job = json.loads(job_path.read_text(encoding="utf8"))
            job["quiet"] = False
            job_path.write_text(json.dumps(job), encoding="utf8")
        subprocess.Popen([str(app / EXE), "--update-worker", str(job_path)], cwd=str(app),
                         close_fds=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except (OSError, ValueError):
        return False


def probe_install(version):
    """Exercise the packaged Qt and library without a user session or a visible window."""
    from . import __version__
    if version != __version__:
        return 1
    from PySide6.QtWidgets import QApplication
    from .library import Preferences, load_cards
    from .windows import ReferenceWindow
    app = QApplication([EXE])
    with tempfile.TemporaryDirectory() as tmp:
        window = ReferenceWindow(load_cards(), Preferences(Path(tmp) / "preferences.json"), hunt_only=True)
        window.ensurePolished()
        app.processEvents()
        window.deleteLater()
    return 0
