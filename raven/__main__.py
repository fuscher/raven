import logging
import sys
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from . import ASSETS_DIR
from .hotkey import HotkeyReceiver
from .images import ImageCache
from .library import Preferences, load_cards
from .titlebar import transparent_icon
from .windows import STYLE, ReferenceWindow
from .wiki import WikiCache
from .wiki_map import WikiMapCache


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    app = QApplication(sys.argv)
    app.setApplicationName("RAVEN")
    source = QIcon(str(ASSETS_DIR / "raven-a-refined.ico"))
    app.setWindowIcon(transparent_icon(source.pixmap(QSize(256, 256), 1.0).toImage()))
    app.setStyleSheet(STYLE)
    settings_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    preferences = Preferences(Path(settings_dir) / "preferences.json")
    cards = load_cards()
    cache = WikiCache(Path(settings_dir) / "wiki", cards)
    images = ImageCache(Path(settings_dir) / "wiki" / "images")
    maps = WikiMapCache(Path(settings_dir) / "wiki" / "maps")
    main_window = ReferenceWindow(cards, preferences, cache=cache, images=images, maps=maps)
    floating = ReferenceWindow(cards, preferences, compact=True, maps=maps)

    def show_floating() -> None:
        if floating.isMinimized():
            floating.setWindowState(floating.windowState() & ~Qt.WindowState.WindowMinimized)
        floating.show()
        floating.raise_()

    def toggle_floating() -> None:
        if floating.isVisible() and not floating.isMinimized():
            floating.hide()
        else:
            show_floating()

    def shutdown() -> None:
        hotkey.unregister()
        main_window.remember_position()
        floating.remember_position()
        preferences.save()

    main_window.window_button.clicked.connect(show_floating)
    floating.window_button.clicked.connect(floating.hide)
    hotkey = HotkeyReceiver(toggle_floating)

    def bind_shortcut(label):
        saved = True

        def persist():
            nonlocal saved
            saved = preferences.set_option("hotkey", label)
            return saved

        ok = hotkey.register(label, persist if label != preferences.options["hotkey"] else None)
        for window in (main_window, floating):
            window.set_hotkey_available(bool(hotkey.label))
        if ok:
            message = f"全局快捷键已生效  ·  {label}"
        else:
            message = "无法注册该组合，可能已被占用。" if saved else "无法保存设置。"
            if hotkey.label:
                message += f" 仍使用 {hotkey.label}。"
        main_window.settings.feedback.setText(message)

    main_window.settings.shortcut_requested.connect(bind_shortcut)
    bind_shortcut(preferences.options["hotkey"])
    app.aboutToQuit.connect(shutdown)
    main_window.show()
    if preferences.options["show_on_start"]:
        show_floating()
    if preferences.options["auto_cache"]:
        cache.start(section for section in cache.groups if section not in cache.saved)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
