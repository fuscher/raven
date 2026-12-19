import re
import shutil
import stat
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QFile

from .images import TARGET_WIDTHS, image_card_stem, target_filename


LEGACY_SECTIONS = ("常用特质", "地图", "游戏模式")


def cache_entry_exists(path: Path, expected_type) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    junction = getattr(info, "st_reparse_tag", 0) == stat.IO_REPARSE_TAG_MOUNT_POINT
    if junction or not expected_type(info.st_mode):
        raise OSError(f"缓存路径的类型不受支持。\n{path}")
    return True


def cache_paths(root: Path, wiki, images, maps) -> list[Path]:
    """List RAVEN's current and legacy cache files relative to the given root."""
    return known_cache_files(root, wiki.groups, bool(images), maps.filenames() if maps else ())


def known_cache_files(root, groups, images, map_names):
    """Shared allowlist for the settings page and the offline uninstaller."""
    candidates = [Path(f"{section}.json") for section in (*groups, *LEGACY_SECTIONS)]
    if images and cache_entry_exists(root / "images", stat.S_ISDIR):
        stems = {image_card_stem(card).lower() for group in groups.values()
                 for card in group if card.wiki_image}
        hashed_stems = {stem[:52] for stem in stems}
        candidates.extend(Path("images", target_filename(card)) for group in groups.values()
                          for card in group if card.wiki_image and card.section in TARGET_WIDTHS)
        for path in sorted((root / "images").iterdir()):
            if path.suffix.lower() != ".png":
                continue
            stem = path.stem.lower()
            hashed = re.fullmatch(r"(.+)-[0-9a-f]{8}", stem)
            if stem in stems or (hashed and hashed[1] in hashed_stems):
                candidates.append(path.relative_to(root))
    if map_names and cache_entry_exists(root / "maps", stat.S_ISDIR):
        candidates.extend(Path("maps", name) for name in map_names)
    return [path for path in dict.fromkeys(candidates) if cache_entry_exists(root / path, stat.S_ISREG)]


def files_match(first: Path, second: Path) -> bool:
    with first.open("rb") as source, second.open("rb") as target:
        while chunk := source.read(64 * 1024):
            if chunk != target.read(len(chunk)):
                return False
        return not target.read(1)


@contextmanager
def copy_cache_files(source: Path, target: Path, paths: list[Path]):
    """Keep existing destination files intact and roll back newly published files on failure."""
    pending = []
    for relative in paths:
        destination = target / relative
        if cache_entry_exists(destination, stat.S_ISREG):
            if not files_match(source / relative, destination):
                raise OSError(f"新目录已有内容不同的同名缓存。\n{destination}")
        else:
            pending.append(relative)

    if not pending:
        yield
        return

    published = []
    try:
        with TemporaryDirectory(prefix=".raven-migration-", dir=target) as temp_dir:
            staging = Path(temp_dir)
            for relative in pending:
                staged = staging / relative
                staged.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / relative, staged)
            for relative in pending:
                destination = target / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                cache_entry_exists(destination.parent, stat.S_ISDIR)
                staged = QFile(str(staging / relative))
                if not staged.rename(str(destination)):
                    raise OSError(f"无法写入新目录。\n{destination}\n{staged.errorString()}")
                published.append(destination)
        yield
    except (OSError, RuntimeError) as error:
        cleanup_error = None
        for destination in reversed(published):
            try:
                destination.unlink(missing_ok=True)
            except OSError as rollback_error:
                cleanup_error = rollback_error
        if cleanup_error:
            raise OSError(f"{error}\n新目录中有复制的文件未能清理。\n{cleanup_error}") from error
        raise
