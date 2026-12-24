"""Sync the two README download entries from a published Hunt release."""
import argparse
import hashlib
import json
import os
import re
import tomllib
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REPO = "fuscher/raven"
BASE = f"https://github.com/{REPO}/releases"
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+)?"
SUMS = "Hunt-SHA256SUMS.txt"


def version_parts(version):
    if not re.fullmatch(VERSION, version):
        raise ValueError(f"无效版本号 {version}")
    core, stage, number = re.fullmatch(r"([\d.]+)(a|b|rc)?(\d*)", version).groups()
    rank = ("a", "b", "rc", None).index(stage)
    label = ("Alpha", "Beta", "RC", "")[rank]
    key = (*map(int, core.split(".")), rank, int(number or 0))
    return key, f"{core} {label} {number}".rstrip()


def verified_assets(version, release, checksums):
    tag = f"v{version}-hunt"
    if (release["tag_name"] != tag or release["draft"] or not release["published_at"]
            or release["html_url"] != f"{BASE}/tag/{tag}"):
        raise ValueError("发行版尚未发布或与目标标签不符")
    assets = {a["name"]: a for a in release["assets"]}
    if len(assets) != len(release["assets"]):
        raise ValueError("附件名称重复")
    expected = {}
    for line in checksums.decode("ascii").splitlines():
        digest, filename = line.split()
        if filename in expected or not re.fullmatch("[0-9a-fA-F]{64}", digest):
            raise ValueError("校验清单无效")
        expected[filename] = digest.lower()
    expected[SUMS] = hashlib.sha256(checksums).hexdigest()
    for name in [SUMS, *(f"RAVEN-{version}-{s}" for s in ("Setup.exe", "Portable.zip", "Package.zip"))]:
        a = assets.get(name)
        if (not a or a["state"] != "uploaded" or a["size"] <= 0
                or a["browser_download_url"] != f"{BASE}/download/{tag}/{name}"
                or name not in expected or a.get("digest") != "sha256:" + expected[name]):
            raise ValueError(f"附件缺失或校验失败 {name}")
    return assets


def render(text, version, assets):
    # Only replace known release fields. A changed layout must not produce a partial update.
    def replace(old, new, count=1):
        nonlocal text
        if text.count(old) != count:
            raise ValueError(f"README 下载区格式已变化，请检查 {old}")
        text = text.replace(old, new)

    old, = re.findall(re.escape(BASE) + rf'/tag/v({VERSION})-hunt">发行说明', text)
    old_key, old_label = version_parts(old)
    key, label = version_parts(version)
    if key < old_key:
        raise ValueError("禁止将 README 回退到旧版")
    replace("64 位 · " + old_label, "64 位 · " + label)
    replace(f"{BASE}/tag/v{old}-hunt", f"{BASE}/tag/v{version}-hunt")
    prefix = f"{BASE}/download/v{old}-hunt/"
    replace(prefix + SUMS, assets[SUMS]["browser_download_url"])
    for suffix in ("Setup.exe", "Portable.zip"):
        asset = assets[f"RAVEN-{version}-{suffix}"]
        url = asset["browser_download_url"]
        replace(f"{prefix}RAVEN-{old}-{suffix}", url, 2)
        pattern = re.escape(url + ")** · ") + r"\d+\.\d MiB"
        text, count = re.subn(pattern, f"{url})** · {asset['size'] / 1048576:.1f} MiB", text)
        if count != 1:
            raise ValueError(f"README 缺少 {suffix} 大小")
    return text


def fetch(url):
    request = Request(url)
    token = os.environ.get("GH_TOKEN")
    if token and url.startswith(f"https://api.github.com/repos/{REPO}/"):
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urlopen(request, timeout=30) as response:
        return response.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="GitHub release event tag")
    parser.add_argument("--check", action="store_true", help="检查是否同步，不写文件")
    args = parser.parse_args()
    manifest = json.loads((ROOT / "update.json").read_bytes())
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
    version_parts(version)
    tag = f"v{version}-hunt"
    if args.tag and args.tag != tag:
        print(f"跳过非当前版本标签 {args.tag}")
        return
    if not args.tag and manifest["version"] != version:
        raise ValueError("更新清单与当前项目版本不一致")
    release = json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}"))
    sums = fetch(f"{BASE}/download/{tag}/{SUMS}")
    assets = verified_assets(version, release, sums)
    if manifest["version"] == version:
        package = assets[f"RAVEN-{version}-Package.zip"]
        if manifest["release_page"] != release["html_url"] or manifest["hunt_package"] != {
            "url": package["browser_download_url"], "size": package["size"],
            "sha256": package["digest"].removeprefix("sha256:")
        }:
            raise ValueError("更新清单与公开版本包不一致")
    path = ROOT / "README.md"
    original = path.read_bytes().decode("utf8")
    result = render(original, version, assets)
    if result != original:
        if args.check:
            raise SystemExit("README 下载信息需要同步")
        path.write_bytes(result.encode("utf8"))
        print(f"README 已同步至 {tag}")
    else:
        print(f"README 与 {tag} 一致")


if __name__ == "__main__":
    main()
