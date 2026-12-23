"""Inventory for the Windows Hunt portable edition, shared by build and updater."""
import hashlib
import json
import re
from pathlib import PureWindowsPath

INVENTORY = "_internal/raven-files.json"
FORMAT = "raven-hunt-win64-v1"
EXE = "RAVEN.exe"


class UpdateError(RuntimeError):
    """The package or installation cannot be updated safely."""


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def managed_path(root, name):
    if not isinstance(name, str) or not (name in (EXE, "启动帮助.txt") or name.startswith("_internal/")):
        raise UpdateError("程序文件清单路径无效")
    path = root
    for part in name.split("/"):
        if (not part or part.endswith((" ", ".")) or any(c in part for c in '\\:*?"<>|')
                or PureWindowsPath(part).is_reserved()):
            raise UpdateError("程序文件名无效")
        path = path / part
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise UpdateError(f"遇到链接，请手动更新：{name}")
    return path


def check_entries(root, entries):
    if not isinstance(entries, dict) or EXE not in entries or "_internal/PySide6/Qt6Core.dll" not in entries:
        raise UpdateError("缺少猎杀便携版程序文件")
    seen = set()
    for name, value in entries.items():
        managed_path(root, name)
        if name.casefold() in seen or not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
            raise UpdateError("程序清单重复或校验值无效")
        seen.add(name.casefold())


def read_inventory(root, *, exact=False, checkpoint=None):
    path = managed_path(root, INVENTORY)
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError) as error:
        raise UpdateError("没有可用的便携版清单，请手动更新") from error
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise UpdateError("不是受支持的猎杀便携版")
    entries = data.get("files")
    check_entries(root, entries)
    if any(key.casefold() == INVENTORY.casefold() for key in entries):
        raise UpdateError("程序清单不可引用自身")
    entries[INVENTORY] = digest(path)
    for name, expected in entries.items():
        if checkpoint:
            checkpoint()
        file = root / name
        if not file.is_file() or digest(file) != expected:
            raise UpdateError(f"程序文件已改变，请手动更新：{name}")
    if exact and any(p.is_symlink() or (not p.is_dir() and p.relative_to(root).as_posix() not in entries)
                     for p in root.rglob("*")):
        raise UpdateError("更新包包含清单之外的文件")
    return entries


def make_inventory(root, version):
    """Only called against the freshly built, isolated PyInstaller output."""
    files = {p.relative_to(root).as_posix(): digest(p) for p in sorted(root.rglob("*"))
             if p.is_file() and p != root / INVENTORY}
    check_entries(root, files)
    (root / INVENTORY).write_text(json.dumps(
        {"format": FORMAT, "version": version, "files": files}, indent=2, ensure_ascii=False
    ) + "\n", encoding="utf8")
    read_inventory(root, exact=True)
