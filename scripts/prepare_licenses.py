"""Prepare the Hunt release's offline credits and corresponding Qt sources."""
import argparse
import hashlib
import json
import ssl
import sys
import urllib.request
import zipfile
from decimal import __libmpdec_version__
from importlib.metadata import version
from pathlib import Path
from urllib.parse import quote

if __package__:
    from .windows_runtime import microsoft_runtime
else:
    from windows_runtime import microsoft_runtime

ROOT = Path(__file__).resolve().parents[1]
QT = "6.12.1"
HUNT_DATA_FILES = (
    "arsenal.json", "catalog.json", "christmas_crates.json", "desalle_points.json",
    "lawson_points.json", "mammon_points.json", "stillwater_points.json", "weapon_stats.json",
)
HASHES = {
    "qtbase": "cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53",
    "qtimageformats": "20a40732228cf0734c5b2335d4a816c1cab97dcdcc6d13073c0b1065e1c6c608",
    "qtsvg": "6a7157a9a0556a129ae6582c7fbe57a0d6c0b83083cfcbd38d5d4a93b30c46e1",
    "pyside-setup": "0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300",
}


def wiki_sources():
    lines = ["Hunt: Showdown 1896 Wiki 社区贡献者 · RAVEN 中文节译、摘要与整理",
             "CC BY-SA 4.0 https://creativecommons.org/licenses/by-sa/4.0/",
             "每项依次列出中文资料对应的原始修订和贡献者编辑历史。图片另见文件页。"]
    for filename in ("catalog.json", "arsenal.json"):
        cards = json.loads((ROOT / "raven/data" / filename).read_text(encoding="utf8"))
        for card in cards:
            page = "https://huntshowdown.wiki.gg/wiki/" + quote(card["wiki_page"].replace(" ", "_"))
            lines.extend(["", card["name"] + " · " + card["id"],
                          f"{page}?oldid={int(card['wiki_revision'])}", page + "?action=history"])
            if card.get("wiki_image"):
                lines.append("https://huntshowdown.wiki.gg/wiki/" + quote(card["wiki_image"].replace(" ", "_"), safe=":/"))
    return "\n".join(lines) + "\n"


def package_sources():
    from PySide6.QtCore import qVersion
    if (sys.version_info[:3] != (3, 12, 10) or not ssl.OPENSSL_VERSION.startswith("OpenSSL 3.0.16 ")
            or __libmpdec_version__ != "2.5.1"
            or version("pyinstaller") != "6.22.3" or qVersion() != QT
            or any(version(p) != QT for p in ("PySide6-Essentials", "shiboken6"))):
        raise RuntimeError("构建环境与第三方声明不符，请核实版本、更新许可和源码附件")
    cache = ROOT / "build/HuntSources"
    cache.mkdir(parents=True, exist_ok=True)
    checksums = []
    for module, digest in HASHES.items():
        path = cache / f"{module}-everywhere-src-{QT}.tar.xz"
        if not path.exists():
            base = (f"QtForPython/pyside6/PySide6-{QT}-src" if module == "pyside-setup"
                    else f"qt/6.12/{QT}/submodules")
            url = f"https://download.qt.io/official_releases/{base}/{path.name}"
            with urllib.request.urlopen(url, timeout=120) as response:
                path.write_bytes(response.read())
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"源码校验失败，请检查 {path}")
        checksums.append(f"{digest}  {path.name}")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with zipfile.ZipFile(dist / f"RAVEN-Qt-{QT}-sources.zip", "w") as archive:
        for line in checksums:
            path = cache / line.split()[1]
            archive.write(path, path.name)
        archive.writestr("SHA256SUMS.txt", "\n".join(checksums) + "\n")


def verify_package(path):
    required = [ROOT / name for name in ("LICENSE", "ATTRIBUTION.md", "THIRD_PARTY_NOTICES.md")]
    required.extend((ROOT / "licenses").glob("*.txt"))
    with zipfile.ZipFile(path) as archive:
        prefix = "RAVEN/_internal/"
        for file in required:
            if archive.read(prefix + file.relative_to(ROOT).as_posix()) != file.read_bytes():
                raise ValueError(f"许可文件不一致 {file}")
        names = archive.namelist()
        data_prefix = prefix + "raven/data/"
        bundled_data = {name.removeprefix(data_prefix) for name in names
                        if name.startswith(data_prefix) and not name.endswith("/")}
        expected_data = set(HUNT_DATA_FILES)
        if bundled_data != expected_data:
            raise ValueError(f"猎杀发行包数据不符：{sorted(bundled_data ^ expected_data)}")
        if archive.read("RAVEN/启动帮助.txt") != (ROOT / "packaging/启动帮助.txt").read_bytes():
            raise ValueError("启动帮助文件不一致")
        for name in names:
            if microsoft_runtime(name):
                raise ValueError(f"发行包不得包含 Microsoft 运行库或安装程序 {name}")
        if "RAVEN/RAVEN.exe" not in names or prefix + "PySide6/Qt6Core.dll" not in names:
            raise ValueError("缺少程序或可替换的 Qt 运行库")
        allowed = {"bayou.png", "intro-atlas.png", "intro-copper.png", "intro-signal.png",
                   "raven-cutout.ico", "raven-logo.png", "raven-relief.ico"}
        for name in names:
            if ("tarkov" in name.lower() or
                    (name.lower().endswith((".png", ".jpg", ".jpeg", ".ico", ".svg", ".webp", ".bmp"))
                     and name not in {prefix + "raven/assets/" + a for a in allowed})):
                raise ValueError(f"发现未核对的发行资源 {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--index-only", action="store_true")
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.verify:
        verify_package(args.verify)
        sys.exit(0)
    (ROOT / "licenses/Wiki-Sources.txt").write_text(wiki_sources(), encoding="utf8", newline="\n")
    if not args.index_only:
        package_sources()
