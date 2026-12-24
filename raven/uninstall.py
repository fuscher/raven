"""Interactive cleanup for the portable Hunt edition. Never remove whole directory trees."""
import stat
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QLabel,
    QTreeWidget, QTreeWidgetItem,
)

from . import ASSETS_DIR
from .cache_files import cache_entry_exists, known_cache_files
from .dialogs import MessageDialog, RavenDialog
from .instance import MAIN_TITLE, SessionGuard, windows_with_title
from .library import Preferences, load_cards
from .theme import stylesheet
from .wiki_map import WikiMapCache

def check_directory(folder):
    if not folder.is_absolute() or folder == Path(folder.anchor) or ".." in folder.parts:
        raise OSError(f"不支持的目录：{folder}")
    for part in (*reversed(folder.parents), folder):
        info = part.lstat()
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError(f"跳过链接或重定向目录：{part}")
        if not stat.S_ISDIR(info.st_mode):
            raise OSError(f"跳过非普通目录：{part}")


def inventory(config, pending_preferences=False):
    prefs_file = config / "preferences.json"
    if config.exists():
        check_directory(config)
        cache_entry_exists(prefs_file, stat.S_ISREG)
    prefs = Preferences(prefs_file)
    groups = {}
    for card in load_cards():
        groups.setdefault(card.section, []).append(card)
    entries = []
    warnings = []
    for root in dict.fromkeys((prefs.default_cache_root, prefs.cache_root)):
        custom = root != prefs.default_cache_root
        try:
            if not root.exists():
                continue
            check_directory(root)
            paths = known_cache_files(root, groups, True, WikiMapCache.filenames())
            if paths:
                entries.append(("自定义缓存" if custom else "默认缓存", root, paths, not custom))
        except OSError as error:
            warnings.append(str(error))
    if pending_preferences or prefs_file.is_file():
        entries.append(("共享设置、收藏、图钉和译文（含双游戏版设置）", config, [Path(prefs_file.name)], False))
    return entries, warnings


def remove_files(selected):
    removed, errors = 0, []
    for root, relative in selected:
        path = root / relative
        try:
            if relative.anchor or ".." in relative.parts:
                raise OSError(f"非法路径：{relative}")
            check_directory(path.parent)
            if cache_entry_exists(path, stat.S_ISREG):
                path.unlink()
                removed += 1
        except OSError as error:
            errors.append(f"{path}  {error}")
    return removed, errors


class CleanupDialog(RavenDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent, "卸载 RAVEN 渡鸦")
        self.resize(610, 455)
        layout = self.body
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel("请选择要永久删除的内容。展开分类可逐项核对。"))
        info = QLabel("猎杀专版和双游戏版共享设置与缓存。自定义目录按文件名匹配，请确认没有同名的个人文件。"
                      "其他文件、历史自定义目录、手动导出的报告和塔科夫地图标记将保留。")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setTextElideMode(Qt.ElideMiddle)
        layout.addWidget(self.tree)
        self.items = []
        entries, self.warnings = inventory(config, pending_preferences=parent is not None)
        for title, root, files, default in entries:
            parent = QTreeWidgetItem(self.tree, [f"{title} · {len(files)} 个文件"])
            parent.setFlags(parent.flags() | Qt.ItemIsAutoTristate | Qt.ItemIsUserCheckable)
            parent.setToolTip(0, str(root))
            parent.setText(0, f"{title} · {len(files)} 个文件   {root}")
            for relative in files:
                child = QTreeWidgetItem(parent, [str(root / relative)])
                child.setToolTip(0, str(root / relative))
                child.setCheckState(0, Qt.Checked if default else Qt.Unchecked)
                self.items.append((child, root, relative))
        if not entries:
            self.tree.setHeaderHidden(False)
            self.tree.setHeaderLabel("未找到可清理的本地文件")
        if self.warnings:
            warning = QLabel("部分目录无法检查，已跳过。\n" + "\n".join(self.warnings))
            warning.setTextFormat(Qt.PlainText)
            warning.setWordWrap(True)
            layout.addWidget(warning)
        note = QLabel("此处仅清理数据。安装版请从 Windows 设置卸载，便携版请退出后移除目录。")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox()
        apply = buttons.addButton("确认删除所选内容", QDialogButtonBox.DestructiveRole)
        apply.setAutoDefault(False)
        apply.clicked.connect(self.accept)
        cancel = buttons.addButton("取消", QDialogButtonBox.RejectRole)
        cancel.setDefault(True)
        cancel.clicked.connect(self.reject)
        layout.addWidget(buttons)

    def selected_files(self):
        return [(root, rel) for item, root, rel in self.items if item.checkState(0) == Qt.Checked]


def confirm_cleanup(config, parent=None):
    dialog = CleanupDialog(config, parent)
    try:
        if dialog.exec() != QDialog.Accepted:
            return None
        files = dialog.selected_files()
        if not files:
            return None
        question = "渡鸦将退出。\n" if parent else ""
        question += f"永久删除所选的 {len(files)} 个数据文件。\n"
        question += "确定继续吗？"
        if not MessageDialog.confirm(parent, "最终确认", question, accept="确定", reject="取消",
                                     destructive=True):
            return None
        return files
    finally:
        dialog.deleteLater()


def finish_cleanup(files):
    count, errors = remove_files(files)
    if errors:
        MessageDialog.warning(None, "清理未完成", f"已清理 {count} 个文件，程序保留供重试。\n" +
                              "\n".join(errors[:5]))
        return 1
    MessageDialog.information(None, "RAVEN", f"已清理 {count} 个数据文件。")
    return 0


def uninstall():
    app = QApplication([sys.argv[0]])
    app.setApplicationName("RAVEN")
    app.setWindowIcon(QIcon(str(ASSETS_DIR / "raven-relief.ico")))
    location = QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation)
    if location:
        prefs = Preferences(Path(location) / "preferences.json")
        app.setStyleSheet(stylesheet(prefs.options["theme"]))
    guard = SessionGuard()
    try:
        if not guard.acquire() or next(windows_with_title(MAIN_TITLE), None):
            MessageDialog.warning(None, "RAVEN", "请先退出所有版本的渡鸦，再清理个人数据。")
            return 1
        if not location:
            raise OSError("无法确定渡鸦配置目录。")
        plan = confirm_cleanup(Path(location))
        return finish_cleanup(plan) if plan else 0
    except OSError as error:
        MessageDialog.warning(None, "无法清理", str(error))
        return 1
    finally:
        guard.close()
