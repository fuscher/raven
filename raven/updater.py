"""Transactional updater worker used by frozen portable builds.

The worker runs from a temporary copy of the application. This keeps the
original installation directory free of executable locks while it is replaced.
"""

import hashlib
import json
import os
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

MAX_PACKAGE_BYTES = 1024 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024
STARTUP_CONFIRM_TIMEOUT = 30
STARTUP_STABILITY_SECONDS = 3
UPDATE_MARKER_NAME = ".raven-update-pending.json"


class UpdateError(RuntimeError):
    """Raised when an update cannot be downloaded or installed safely."""


def _safe_member_path(root: Path, name: str) -> Path:
    if not name or "\x00" in name:
        raise UpdateError("更新包包含无效路径")
    path = Path(name)
    if path.is_absolute() or any(part == ".." for part in path.parts):
        raise UpdateError("更新包包含越界路径")
    destination = (root / path).resolve()
    if destination != root and root not in destination.parents:
        raise UpdateError("更新包包含越界路径")
    return destination


def download_and_verify(url: str, destination: Path, expected_sha256: str) -> Path:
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
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_PACKAGE_BYTES:
                    raise UpdateError("更新包超过大小限制")
                digest.update(chunk)
                output.write(chunk)
    except (OSError, urllib.error.URLError) as error:
        destination.unlink(missing_ok=True)
        raise UpdateError(f"下载更新包失败：{error}") from error
    if digest.hexdigest().lower() != expected_sha256.lower():
        destination.unlink(missing_ok=True)
        raise UpdateError("更新包 SHA-256 校验失败")
    return destination


def extract_package(package: Path, staging: Path) -> Path:
    """Safely extract a ZIP and return the directory containing the app files."""
    staging.mkdir(parents=True, exist_ok=True)
    root = staging.resolve()
    try:
        with zipfile.ZipFile(package) as archive:
            for member in archive.infolist():
                destination = _safe_member_path(root, member.filename)
                mode = (member.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise UpdateError("更新包不允许包含符号链接")
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, destination.open("wb") as output:
                    shutil.copyfileobj(source, output, CHUNK_SIZE)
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


def replace_installation(staged_app: Path, install_dir: Path, backup_dir: Path) -> None:
    """Atomically swap the installation directory and restore it on failure."""
    if not staged_app.is_dir() or not install_dir.is_dir():
        raise UpdateError("找不到待替换的程序目录")
    if backup_dir.exists():
        raise UpdateError("备份目录已存在，拒绝覆盖")
    moved_old = False
    try:
        os.replace(install_dir, backup_dir)
        moved_old = True
        os.replace(staged_app, install_dir)
    except (OSError, ValueError) as error:
        if moved_old and not install_dir.exists():
            try:
                os.replace(backup_dir, install_dir)
            except OSError as rollback_error:
                raise UpdateError(f"更新失败且回滚失败：{rollback_error}") from error
        raise UpdateError(f"替换程序失败：{error}") from error


def _write_marker(install_dir: Path, backup_dir: Path, helper_root: Path, executable: str) -> Path:
    marker = install_dir / UPDATE_MARKER_NAME
    marker.write_text(json.dumps({
        "install_dir": str(install_dir),
        "backup_dir": str(backup_dir),
        "helper_root": str(helper_root),
        "executable": executable,
    }, ensure_ascii=False), encoding="utf-8")
    return marker


def _load_marker(marker_path: Path) -> dict:
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        if not isinstance(marker, dict):
            raise ValueError
        install_dir = Path(marker["install_dir"]).resolve()
        backup_dir = Path(marker["backup_dir"]).resolve()
        if marker_path.resolve() != install_dir / UPDATE_MARKER_NAME:
            raise ValueError
        if backup_dir.parent != install_dir.parent or not backup_dir.name.startswith(f".{install_dir.name}.backup-"):
            raise ValueError
        marker["install_dir"] = install_dir
        marker["backup_dir"] = backup_dir
        helper_value = marker.get("helper_root")
        if not isinstance(helper_value, str) or not helper_value:
            raise ValueError
        marker["helper_root"] = Path(helper_value).resolve()
        return marker
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise UpdateError("更新确认标记无效") from error


def _remove_path(path: Path) -> None:
    if not path or str(path) in (".", ""):
        return
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _schedule_helper_cleanup(path: Path) -> None:
    """Remove a temporary helper after the worker executable has exited."""
    path = Path(path).resolve()
    if not path.name.startswith("raven-update-"):
        return
    try:
        if os.name == "nt":
            script = path.parent / f"raven-cleanup-{uuid.uuid4().hex}.cmd"
            quoted = str(path).replace('"', '""')
            script.write_text(
                "@echo off\n"
                ":retry\n"
                f'rmdir /s /q "{quoted}" >nul 2>&1\n'
                f'if exist "{quoted}" goto retry\n'
                'del "%~f0" >nul 2>&1\n',
                encoding="ascii",
            )
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
            subprocess.Popen(["cmd.exe", "/d", "/c", str(script)], cwd=str(path.parent),
                             close_fds=True, creationflags=flags)
        else:
            subprocess.Popen(["/bin/sh", "-c", 'sleep 1; rm -rf -- "$1"', "cleanup", str(path)], close_fds=True)
    except OSError:
        pass


def cleanup_helper(path: Path) -> None:
    """Remove a completed temporary update helper when no process uses it."""
    path = Path(path).resolve()
    if path.name.startswith("raven-update-"):
        _remove_path(path)


def rollback_pending_update(marker_path: Path) -> bool:
    """Restore the backup described by a pending marker."""
    marker_path = Path(marker_path).resolve()
    marker = _load_marker(marker_path)
    install_dir = marker["install_dir"]
    backup_dir = marker["backup_dir"]
    failed_dir = install_dir.parent / f".{install_dir.name}.failed-{uuid.uuid4().hex}"
    if not backup_dir.is_dir():
        raise UpdateError("找不到更新前备份，无法回滚")
    os.replace(install_dir, failed_dir)
    try:
        os.replace(backup_dir, install_dir)
    except OSError as error:
        os.replace(failed_dir, install_dir)
        raise UpdateError(f"回滚失败：{error}") from error
    _remove_path(failed_dir)
    marker_path.unlink(missing_ok=True)
    return True


def confirm_update(marker_path: Path) -> Path:
    """Record that the new application completed initialization."""
    marker_path = Path(marker_path).resolve()
    marker = _load_marker(marker_path)
    marker["confirmed"] = True
    temporary = marker_path.with_suffix(".confirming")
    temporary.write_text(json.dumps({
        "install_dir": str(marker["install_dir"]),
        "backup_dir": str(marker["backup_dir"]),
        "helper_root": str(marker["helper_root"]),
        "executable": marker.get("executable", ""),
        "confirmed": True,
    }, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, marker_path)
    return marker["helper_root"]


def finalize_update(marker_path: Path) -> bool:
    """Delete rollback material after the new process stays alive."""
    marker_path = Path(marker_path).resolve()
    marker = _load_marker(marker_path)
    if not marker.get("confirmed"):
        raise UpdateError("更新尚未确认")
    marker_path.unlink(missing_ok=True)
    _remove_path(marker["backup_dir"])
    return True


def recover_pending_update(install_dir: Path) -> bool:
    """Recover an interrupted update before a normal application launch."""
    marker = Path(install_dir).resolve() / UPDATE_MARKER_NAME
    if not marker.is_file():
        return False
    data = _load_marker(marker)
    if data.get("confirmed"):
        finalize_update(marker)
        _remove_path(data["helper_root"])
        return True
    restored = rollback_pending_update(marker)
    _remove_path(data["helper_root"])
    return restored


def _process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


def run_worker(job_path: Path) -> int:
    """Run an update job. Return zero only after a successful directory swap."""
    job_path = Path(job_path)
    package = None
    helper_root = job_path.parent
    marker = None
    staging = job_path.parent / "staging"
    try:
        job = json.loads(job_path.read_text(encoding="utf-8"))
        install_dir = Path(job["install_dir"]).resolve()
        parent_pid = int(job.get("parent_pid", 0))
        url = str(job["url"])
        sha256 = str(job["sha256"])
        helper_root = Path(job.get("helper_root", job_path.parent)).resolve()
        if not install_dir.is_dir():
            raise UpdateError("找不到 RAVEN 安装目录")
        package = download_and_verify(url, job_path.parent / "package.zip", sha256)
        deadline = time.monotonic() + 60
        while _process_exists(parent_pid) and time.monotonic() < deadline:
            time.sleep(0.25)
        if _process_exists(parent_pid):
            raise UpdateError("RAVEN 主进程未能退出")
        staged_app = extract_package(package, staging)
        executable = str(job.get("executable", Path(sys.executable).name))
        staged_executable = staged_app / executable
        if not staged_executable.is_file():
            raise UpdateError("更新包缺少启动程序")
        validate_executable(staged_executable)
        backup = install_dir.parent / f".{install_dir.name}.backup-{uuid.uuid4().hex}"
        replace_installation(staged_app, install_dir, backup)
        marker = _write_marker(install_dir, backup, helper_root, executable)
        new_executable = install_dir / executable
        if not new_executable.is_file():
            raise UpdateError("更新包缺少启动程序")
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
    except (KeyError, TypeError, ValueError, OSError, UpdateError, json.JSONDecodeError):
        if marker is not None and Path(marker).is_file():
            try:
                rollback_pending_update(Path(marker))
            except UpdateError:
                pass
        return 1
    finally:
        if package is not None:
            Path(package).unlink(missing_ok=True)
        _schedule_helper_cleanup(helper_root)


def launch_update(*, url: str, sha256: str, install_dir: Path, parent_pid: int) -> bool:
    """Launch the worker from a temporary copy of the frozen app."""
    if not getattr(sys, "frozen", False) or len(sha256) != 64:
        return False
    source_dir = Path(sys.executable).resolve().parent
    install_dir = Path(install_dir).resolve()
    if source_dir != install_dir or not install_dir.is_dir():
        return False
    helper_root = Path(tempfile.mkdtemp(prefix="raven-update-"))
    helper_app = helper_root / "app"
    try:
        shutil.copytree(install_dir, helper_app)
        helper_exe = helper_app / Path(sys.executable).name
        job_path = helper_root / "job.json"
        job_path.write_text(json.dumps({
            "url": url,
            "sha256": sha256,
            "install_dir": str(install_dir),
            "parent_pid": parent_pid,
            "helper_root": str(helper_root),
            "executable": Path(sys.executable).name,
        }, ensure_ascii=False), encoding="utf-8")
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen([str(helper_exe), "--update-worker", str(job_path)],
                         cwd=str(helper_app), close_fds=True, creationflags=flags)
        return True
    except (OSError, shutil.Error):
        shutil.rmtree(helper_root, ignore_errors=True)
        return False
