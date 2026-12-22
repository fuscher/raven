"""Generate inventories and local Hunt release metadata. Never contacts GitHub."""
import argparse
import hashlib
import json
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from raven import __version__
from raven.portable import INVENTORY, make_inventory


def write_manifest(package):
    name = f"RAVEN-{__version__}-win64-Hunt.zip"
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
        "hunt_portable": {"url": f"{base}/download/{tag}/{name}",
                          "size": package.stat().st_size,
                          "sha256": hashlib.sha256(package.read_bytes()).hexdigest()},
        "notes": [
            "旧单文件版请点「立即更新」打开发布页，下载 Hunt 便携 ZIP，解压到新的独立文件夹。",
            "退出旧版后运行新文件夹中的 RAVEN.exe，原有设置和缓存继续使用。无需覆盖或删除旧目录。",
            "目录版更新仅替换清单内的程序文件，保留自行添加的文件。"
        ],
    }
    # Keep the release metadata local until the matching assets are available.
    (ROOT / "update.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--inventory", type=Path)
    group.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    if tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]["version"] != __version__:
        parser.error("pyproject.toml 版本与程序不一致")
    if args.inventory:
        make_inventory(args.inventory, __version__)
    else:
        write_manifest(args.manifest)
