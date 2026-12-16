import logging
import sys
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from . import ASSETS_DIR, __version__
from .hotkey import HotkeyReceiver
from .images import ImageCache
from .library import Preferences, load_cards
from .titlebar import transparent_icon
from .windows import ReferenceWindow
from .theme import stylesheet
from .wiki import WikiCache
from .wiki_map import WikiMapCache


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    app = QApplication(sys.argv)
    app.setApplicationName("RAVEN")
    app.setApplicationVersion(__version__)
    source = QIcon(str(ASSETS_DIR / "raven-a-refined.ico"))
    app.setWindowIcon(transparent_icon(source.pixmap(QSize(256, 256), 1.0).toImage()))
    settings_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    preferences = Preferences(Path(settings_dir) / "preferences.json")

    def update_theme(key):
        if key == "theme":
            app.setStyleSheet(stylesheet(preferences.options["theme"]))

    update_theme("theme")
    preferences.option_changed.connect(update_theme)
    cards = load_cards()
    cache_root = preferences.cache_root
    cache = WikiCache(cache_root, cards)
    images = ImageCache(cache_root / "images")
    maps = WikiMapCache(cache_root / "maps")
    main_window = ReferenceWindow(cards, preferences, cache=cache, images=images, maps=maps)
    floating = ReferenceWindow(cards, preferences, compact=True, maps=maps)

    def show_floating() -> None:
        if not main_window.hunt_selected:
            return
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
        overlay_hotkey.unregister()
        main_window.remember_position()
        floating.remember_position()
        preferences.save()

    main_window.window_button.clicked.connect(show_floating)
    floating.window_button.clicked.connect(floating.hide)
    hotkey = HotkeyReceiver(toggle_floating)

    def toggle_overlay() -> None:
        if not main_window.hunt_selected:
            return
        page = main_window.map_page
        if page.toggle_map_overlay(from_hotkey=True):
            return
        main_window.tabs.setCurrentWidget(page)
        if main_window.isMinimized():
            main_window.setWindowState(main_window.windowState() & ~Qt.WindowState.WindowMinimized)
        main_window.show()
        main_window.raise_()
        main_window.activateWindow()
        page.hint.setText("请先缓存当前地图，再用快捷键打开悬浮图层。")

    overlay_hotkey = HotkeyReceiver(toggle_overlay)

    def bind_shortcut(key, label, receiver):
        saved = True

        def persist():
            nonlocal saved
            saved = preferences.set_option(key, label)
            return saved

        ok = receiver.register(label, persist if label != preferences.options[key] else None)
        if key == "overlay_hotkey":
            main_window.map_page.set_overlay_shortcut(receiver.label)
        else:
            for window in (main_window, floating):
                window.set_hotkey_available(bool(receiver.label))
        if ok:
            message = f"全局快捷键已生效  ·  {label}"
        else:
            message = "无法注册该组合，可能已被占用。" if saved else "无法保存设置。"
            if receiver.label:
                message += f" 仍使用 {receiver.label}。"
        main_window.settings.shortcut_feedback[key].setText(message)

    main_window.settings.shortcut_requested.connect(lambda label: bind_shortcut("hotkey", label, hotkey))
    main_window.settings.overlay_shortcut_requested.connect(
        lambda label: bind_shortcut("overlay_hotkey", label, overlay_hotkey)
    )
    bind_shortcut("hotkey", preferences.options["hotkey"], hotkey)
    bind_shortcut("overlay_hotkey", preferences.options["overlay_hotkey"], overlay_hotkey)
    app.aboutToQuit.connect(shutdown)
    main_window.show()
    if preferences.options["show_on_start"]:
        show_floating()
    if preferences.options["auto_cache"]:
        cache.start(section for section in cache.groups if section not in cache.saved)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
