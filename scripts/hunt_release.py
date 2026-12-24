"""Generate inventories and local Hunt release metadata. Never contacts GitHub."""
import argparse
import hashlib
import json
import sys
import shutil
import tempfile
import subprocess
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from raven import __version__
from raven.portable import INVENTORY, make_inventory
from scripts.prepare_licenses import HUNT_DATA_FILES


def write_source_archive(output):
    paths = [".gitignore", "README.md", "LICENSE", "ATTRIBUTION.md", "THIRD_PARTY_NOTICES.md",
             "launcher.py", "pyproject.toml", "requirements.txt", "update.json",
             "docs/guide.md", "docs/release.md", "docs/官方中文名称对照.md",
             ".github/workflows/release-readme.yml", "packaging/raven.spec",
             "packaging/raven.iss", "packaging/launch_hunt.py", "packaging/启动帮助.txt"]
    patterns = ("raven/*.py", "raven/assets/*", "scripts/*.py", "scripts/*.ps1",
                "native-launcher/Cargo.*", "native-launcher/src/*.rs", "licenses/*.txt", "tests/test_*.py",
                "assets/tarkov/maps/interchange/*.svg")
    files = {ROOT / name for name in paths}
    for pattern in patterns:
        files.update(path for path in ROOT.glob(pattern) if path.is_file())
    files.update(ROOT / "raven/data" / name for name in HUNT_DATA_FILES)
    files.update(ROOT / "docs/screenshots" / name for name in
                 ("library.png", "settings.png", "raven.png", "wordmark.png"))
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, f"RAVEN-{__version__}/{path.relative_to(ROOT).as_posix()}")


def write_manifest(package):
    name = f"RAVEN-{__version__}-Package.zip"
    if package.name != name:
        raise ValueError("版本号与 ZIP 文件名不一致")
    with zipfile.ZipFile(package) as archive:
        prefix = "RAVEN/"
        inventory = json.loads(archive.read(prefix + INVENTORY))
        expected = {prefix + k: v for k, v in inventory["files"].items()}
        files = [item.filename for item in archive.infolist() if not item.is_dir()]
        if (inventory["version"] != __version__ or len(files) != len(set(files))
                or set(files) != set(expected) | {prefix + INVENTORY}):
            raise ValueError("发行清单与包内容不一致")
        for entry, digest in expected.items():
            if hashlib.sha256(archive.read(entry)).hexdigest() != digest:
                raise ValueError(f"文件校验失败 {entry}")
    base = "https://github.com/fuscher/raven/releases"
    tag = f"v{__version__}-hunt"
    # The original single-file updater must always get a release page only.
    manifest = {
        "schema": 1, "project": "raven", "channel": "beta", "version": __version__,
        "release_page": f"{base}/tag/{tag}",
        "hunt_package": {"url": f"{base}/download/{tag}/{name}",
                          "size": package.stat().st_size,
                          "sha256": hashlib.sha256(package.read_bytes()).hexdigest()},
        "notes": [
            "新增独立启动器，提供 Setup 安装版和 Portable 便携版。",
            "旧版请退出后运行安装包，或将 Portable.zip 解压到新文件夹。保留原有设置和缓存。",
            "请从根目录 RAVEN.exe 启动。Package.zip 仅供启动器更新。"
        ],
    }
    # Keep the release metadata local until the matching assets are available.
    (package.parent / "update.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


def launcher_notices():
    metadata = json.loads(subprocess.check_output([
        "cargo", "metadata", "--locked", "--format-version", "1",
        "--manifest-path", str(ROOT / "native-launcher/Cargo.toml")]))
    notices = []
    for package in metadata["packages"]:
        if not package["source"]:
            continue
        directory = Path(package["manifest_path"]).parent
        texts = [path.read_text(encoding="utf8") for path in sorted(directory.glob("LICENSE*")) if path.is_file()]
        if not texts:
            raise ValueError(f"Missing Rust license: {directory.name}")
        notices.extend([directory.name, package["license"], *texts])
    return "\n".join(notices)


def distribute(app, compiler):
    from PyInstaller.utils.win32.icon import CopyIcons_FromIco
    from scripts.prepare_licenses import verify_package
    dist = ROOT / "dist"
    package = dist / f"RAVEN-{__version__}-Package.zip"
    portable = dist / f"RAVEN-{__version__}-Portable.zip"
    shutil.make_archive(str(package.with_suffix("")), "zip", app.parent, app.name)
    verify_package(package)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        root = Path(tmp) / "RAVEN"
        shutil.copytree(app, root / "versions" / __version__)
        shutil.copy2(ROOT / "native-launcher/target/release/raven-launcher.exe", root / "RAVEN.exe")
        CopyIcons_FromIco(str(root / "RAVEN.exe"), [str(ROOT / "raven/assets/raven-relief.ico")])
        shutil.copy2(app / "启动帮助.txt", root)
        (root / "Rust-LICENSES.txt").write_text(launcher_notices(), encoding="utf8")
        (root / "current.json").write_text(json.dumps(dict(current=__version__, previous=None, pending=False)), encoding="utf8")
        subprocess.run([str(root / "RAVEN.exe"), "--check"], check=True, timeout=60)
        (root / ".launcher.lock").unlink(missing_ok=True)
        shutil.make_archive(str(portable.with_suffix("")), "zip", tmp, "RAVEN")
        subprocess.run([compiler, "/Q", f"/DVersion={__version__}", f"/DSourceRoot={root}",
                        str(ROOT / "packaging/raven.iss")], check=True)
    write_manifest(package)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--inventory", type=Path)
    group.add_argument("--manifest", type=Path)
    group.add_argument("--source", type=Path)
    group.add_argument("--distribute", nargs=2, metavar=("APP", "ISCC"))
    args = parser.parse_args()
    if tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]["version"] != __version__:
        parser.error("pyproject.toml 版本与程序不一致")
    if args.inventory:
        make_inventory(args.inventory, __version__)
    elif args.distribute:
        distribute(Path(args.distribute[0]).resolve(), args.distribute[1])
    elif args.manifest:
        write_manifest(args.manifest)
    else:
        write_source_archive(args.source)
