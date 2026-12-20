import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QTimer, Qt, QUrl
from PySide6.QtGui import QCursor, QDesktopServices, QKeySequence, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import ASSETS_DIR, __version__
from .foreground import ForegroundGuard
from .hotkey import HotkeyReceiver, auto_map_active
from .images import ImageCache
from .instance import start_instance
from .map_overlay_controller import MapOverlayController
from .diagnostic_panel import DiagnosticPanel
from .library import Preferences, load_cards
from .startup_intro import StartupIntro
from .theme import PALETTES, stylesheet
from .update_checker import AUTO_CHECK_DELAY_MS, UpdateChecker, should_suppress_update
from .updater import cleanup_helper, confirm_update, launch_update
from .windows import ReferenceWindow
from .wiki import WikiCache
from .wiki_map import WikiMapCache

# 塔科夫模块描述符中的前景策略：仅游戏本体（或渡鸦自身）位于前台时允许切换悬浮层。
TARKOV_PROCESS_NAMES = frozenset({"escapefromtarkov.exe"})


def _load_radar_calibration(map_id: str):
    from .calibration import CalibrationError, load_calibration
    from .tarkov_map_view import interchange_map_dir

    path = interchange_map_dir() / "calibration-outdoor.json"
    try:
        calibration = load_calibration(path)
    except CalibrationError:
        return None
    if map_id and calibration.map_id != map_id:
        return None
    return calibration


def main(*, hunt_only: bool = False, update_marker: str | None = None) -> int:
    logging.basicConfig(level=logging.INFO)
    app = QApplication(sys.argv)
    if not start_instance(app):
        return 0
    app.setApplicationName("RAVEN")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(ASSETS_DIR / "raven-relief.ico")))
    settings_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    preferences = Preferences(Path(settings_dir) / "preferences.json")
    app.setStyleSheet(stylesheet(preferences.options["theme"]))
    cards = load_cards()
    cache_root = preferences.cache_root
    cache = WikiCache(cache_root, cards)
    images = ImageCache(cache_root / "images")
    maps = WikiMapCache(cache_root / "maps")
    main_window = ReferenceWindow(cards, preferences, cache=cache, images=images, maps=maps, hunt_only=hunt_only)
    floating = ReferenceWindow(cards, preferences, compact=True, hunt_only=hunt_only)
    shell = main_window.tarkov_shell
    update_checker = UpdateChecker(main_window)

    def persist_update_metadata(timestamp: float, etag: str, manifest: str) -> None:
        preferences.options["update_last_check_at"] = timestamp
        preferences.options["update_etag"] = etag
        preferences.options["update_manifest_cache"] = manifest
        preferences.save()

    update_checker.last_check_at = preferences.options["update_last_check_at"]
    update_checker.etag = preferences.options["update_etag"]
    update_checker.manifest_cache = preferences.options["update_manifest_cache"]
    update_checker.metadata_changed.connect(persist_update_metadata)

    def check_updates(*, manual: bool = True) -> None:
        started = update_checker.check(force=manual)
        if started:
            main_window.settings.set_update_checking(True)

    def update_check_finished() -> None:
        main_window.settings.set_update_checking(False)

    manual_update_check = False

    def show_update(info) -> None:
        update_check_finished()
        skipped = preferences.options.get("update_skipped_version", "")
        if should_suppress_update(info.version, skipped, manual=manual_update_check):
            main_window.settings.set_update_status(f"已忽略版本 {info.version}")
            return
        main_window.settings.set_update_status(f"发现新版本 {info.version}")
        if not manual_update_check:
            return
        details = "\n".join(f"• {note}" for note in info.notes) or "有新的 RAVEN 版本可用。"
        dialog = QMessageBox(main_window)
        dialog.setWindowTitle("发现更新")
        dialog.setText(f"发现 RAVEN 新版本 {info.version}。\n\n{details}")
        update_button = dialog.addButton("立即更新", QMessageBox.ButtonRole.AcceptRole)
        dialog.addButton("稍后提醒", QMessageBox.ButtonRole.RejectRole)
        ignore_button = dialog.addButton("忽略此版本", QMessageBox.ButtonRole.DestructiveRole)
        dialog.exec()
        if dialog.clickedButton() is update_button:
            started = bool(info.download_url and info.sha256) and launch_update(
                url=info.download_url,
                sha256=info.sha256,
                install_dir=Path(sys.executable).resolve().parent,
                parent_pid=os.getpid(),
            )
            if started:
                QApplication.instance().quit()
            else:
                QDesktopServices.openUrl(QUrl(info.release_page))
        elif dialog.clickedButton() is ignore_button:
            preferences.options["update_skipped_version"] = info.version
            preferences.save()
            main_window.settings.set_update_status(f"已忽略版本 {info.version}")

    def show_up_to_date(version: str) -> None:
        update_check_finished()
        main_window.settings.set_update_status("当前已是最新版本")
        if not manual_update_check:
            return
        QMessageBox.information(main_window, "检查更新", f"当前已是最新版本（{version}）。")

    def show_update_error(message: str) -> None:
        update_check_finished()
        main_window.settings.set_update_status("检查更新失败")
        if not manual_update_check:
            return
        QMessageBox.warning(main_window, "检查更新失败", message)

    def request_manual_update_check() -> None:
        nonlocal manual_update_check
        manual_update_check = True
        check_updates(manual=True)

    def request_background_update_check() -> None:
        nonlocal manual_update_check
        manual_update_check = False
        check_updates(manual=False)

    main_window.settings.check_updates_requested.connect(request_manual_update_check)
    update_checker.update_available.connect(show_update)
    update_checker.up_to_date.connect(show_up_to_date)
    update_checker.failed.connect(show_update_error)

    # ------------------------------------------------------------ 雷达悬浮层
    if shell is not None:
        from .radar_model import RadarModel
        from .radar_overlay import RadarOverlay
        from .tarkov_map_view import MARKER_LAYERS
        from .watcher import ScreenshotWatcher, default_screenshot_directory

        radar_overlay = RadarOverlay(preferences, cache_root)
        radar_model = RadarModel(
            log_path=cache_root / "tarkov" / "logs" / "radar.log",
            position_timeout_s=int(preferences.module_option("tarkov", "position_timeout_s")),
        )
        map_id = str(preferences.module_option("tarkov", "map_id"))
        radar_model.set_map(map_id)
        radar_model.set_calibration(_load_radar_calibration(map_id))
        radar_overlay.set_model(radar_model)
        radar_overlay.set_palette(PALETTES[preferences.options["theme"]])

        def screenshot_directory() -> Path:
            override = str(preferences.module_option("tarkov", "screenshot_dir") or "").strip()
            if override:
                try:
                    return Path(override).expanduser()
                except (OSError, RuntimeError):
                    return default_screenshot_directory()
            return default_screenshot_directory()

        radar_watcher = ScreenshotWatcher(screenshot_directory())
        radar_watcher.discovered.connect(radar_model.handle_file)
        radar_watcher.availability_changed.connect(radar_model.set_directory_available)

        def overlay_markers():
            if shell is None or shell.map_canvas is None:
                return []
            try:
                visibility = preferences.tarkov_overlay().get("layer_visibility", {})
            except Exception:
                visibility = {}
            return [
                marker
                for marker in shell.map_canvas.markers_for_floor("outdoor")
                if visibility.get(marker.layer, True)
            ]

        radar_overlay.set_marker_source(overlay_markers)
        if shell is not None and shell.map_canvas is not None:
            try:
                saved_layers = preferences.tarkov_overlay().get("layer_visibility", {})
            except Exception:
                saved_layers = {}
            if shell.legend_card is not None:
                for layer, item in shell.legend_card.rows.items():
                    visible = bool(saved_layers.get(layer, True))
                    item.setCheckState(0, Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
            else:
                for layer, _, _ in MARKER_LAYERS:
                    shell.map_canvas.set_layer_visible(layer, bool(saved_layers.get(layer, True)))

            def save_overlay_layers(layer: str, visible: bool) -> None:
                try:
                    current = dict(preferences.tarkov_overlay().get("layer_visibility", {}))
                except Exception:
                    current = {}
                current[layer] = bool(visible)
                preferences.set_tarkov_overlay(layer_visibility=current)

            shell.map_canvas.markers_changed.connect(lambda *_: radar_overlay.update())
            shell.map_canvas.layer_visibility_changed.connect(save_overlay_layers)
            shell.map_canvas.layer_visibility_changed.connect(lambda *_: radar_overlay.update())

        def show_radar_overlay() -> None:
            radar_overlay.show()
            radar_overlay.raise_()

        def activate_radar() -> None:
            radar_watcher.start()
            radar_model.set_radar_enabled(True)
            show_radar_overlay()

        def deactivate_radar() -> None:
            radar_watcher.stop()
            radar_model.set_radar_enabled(False)
            if radar_overlay.editing:
                radar_overlay.lock()
            radar_overlay.hide_radar()

        def toggle_radar(enabled: bool) -> None:
            enabled = bool(enabled)
            preferences.set_module_option("tarkov", "radar_enabled", enabled)
            actual = bool(preferences.module_option("tarkov", "radar_enabled"))
            if shell is not None:
                shell.set_radar_enabled(actual)
            if actual and not main_window.hunt_selected:
                activate_radar()
            else:
                deactivate_radar()

        def open_overlay_editor() -> None:
            if main_window.hunt_selected:
                return
            if not bool(preferences.module_option("tarkov", "radar_enabled")):
                return
            radar_overlay.edit()

    # ------------------------------------------------------------ Hunt 小窗与悬浮层
    def show_floating() -> None:
        if not main_window.hunt_selected:
            return
        if floating.isMinimized():
            floating.setWindowState(floating.windowState() & ~Qt.WindowState.WindowMinimized)
        floating.show()
        floating.raise_()

    def toggle_floating() -> None:
        if not main_window.hunt_selected:
            return
        if floating.isVisible() and not floating.isMinimized():
            floating.hide()
        else:
            show_floating()

    auto_map = MapOverlayController(main_window.map_page)
    auto_map.status.connect(main_window.settings.recognition_status.setText)
    main_window.settings.reset_overlay.clicked.connect(auto_map.cancel)

    def toggle_hunt_overlay() -> None:
        if not main_window.hunt_selected:
            return
        if auto_map_active(preferences.options):
            auto_map.press()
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

    def edit_hunt_overlay() -> None:
        if not main_window.hunt_selected:
            return
        page = main_window.map_page
        if not page.wiki:
            return
        page.edit_map_overlay()

    tarkov_hotkeys = {}
    if shell is not None:
        # 塔科夫下悬浮层快捷键只切显示/隐藏，不改变监听；守卫在触发回调内判定。
        radar_guard = ForegroundGuard(process_names=TARKOV_PROCESS_NAMES)

        def toggle_tarkov_overlay() -> None:
            if main_window.hunt_selected:
                return
            if not bool(preferences.module_option("tarkov", "radar_enabled")):
                return
            if not radar_model.radar_enabled:
                return
            radar_overlay.toggle_visibility()

        def toggle_radar_enabled() -> None:
            toggle_radar(not bool(preferences.module_option("tarkov", "radar_enabled")))

        def toggle_radar_mode() -> None:
            if radar_model.radar_enabled:
                radar_overlay.set_mode("overview" if radar_overlay.mode == "local" else "local")

        def accept_radar_shortcut() -> bool:
            return not main_window.hunt_selected and radar_guard.allows()

        tarkov_hotkeys = {
            "overlay_hotkey": HotkeyReceiver(toggle_tarkov_overlay, accept_radar_shortcut),
            "radar_toggle_hotkey": HotkeyReceiver(toggle_radar_enabled, accept_radar_shortcut),
            "radar_mode_hotkey": HotkeyReceiver(toggle_radar_mode, accept_radar_shortcut),
            "radar_edit_hotkey": HotkeyReceiver(open_overlay_editor, accept_radar_shortcut),
        }

    def accept_hunt_shortcut() -> bool:
        return main_window.hunt_selected

    def add_quick_mark() -> None:
        main_window.map_page.add_quick_mark_at_global(QCursor.pos())

    def remove_quick_mark() -> None:
        main_window.map_page.remove_quick_mark_at_global(QCursor.pos())

    def clear_quick_marks() -> None:
        main_window.map_page.clear_quick_marks()

    hunt_hotkeys = {
        "hotkey": HotkeyReceiver(toggle_floating, accept_hunt_shortcut),
        "overlay_hotkey": HotkeyReceiver(toggle_hunt_overlay, accept_hunt_shortcut),
        "overlay_edit_hotkey": HotkeyReceiver(edit_hunt_overlay, accept_hunt_shortcut),
        "quick_mark_hotkey": HotkeyReceiver(add_quick_mark, accept_hunt_shortcut),
        "quick_mark_remove_hotkey": HotkeyReceiver(remove_quick_mark, accept_hunt_shortcut),
        "quick_mark_clear_hotkey": HotkeyReceiver(clear_quick_marks, accept_hunt_shortcut),
    }

    auto_map.bind_input(hunt_hotkeys["overlay_hotkey"])
    diagnostics = DiagnosticPanel(main_window.settings, auto_map, hunt_hotkeys["overlay_hotkey"])

    def bind_shortcut(hunt: bool, key: str, label: str) -> None:
        if hunt != main_window.hunt_selected:
            return
        if hunt:
            receiver = hunt_hotkeys[key]
            current = preferences.options[key]
            settings = main_window.settings
        else:
            receiver = tarkov_hotkeys[key]
            current = preferences.module_option("tarkov", key)
            settings = shell
        saved = True

        def persist():
            nonlocal saved
            if hunt:
                saved = preferences.set_option(key, label)
            else:
                saved = preferences.set_module_option("tarkov", key, label)
            return saved

        ok = receiver.register(label, persist if label != current else None)
        if hunt and key == "overlay_hotkey":
            if not ok and auto_map.diagnostics is not None:
                auto_map.diagnostics.registration_failures += 1
            main_window.map_page.set_overlay_shortcut(receiver.label)
            # persist() emits option_changed before register() publishes the new binding.
            if auto_map.active and auto_map_active(preferences.options):
                if auto_map.enabled != auto_map.shortcut_ready():
                    auto_map.configure(True)
            diagnostics.sync()
        elif hunt and key == "hotkey":
            for window in (main_window, floating):
                window.set_hotkey_available(bool(receiver.label))
        if ok:
            message = f"全局快捷键已生效  ·  {label}"
        else:
            message = "无法注册该组合，可能已被占用。" if saved else "无法保存设置。"
            if receiver.label:
                message += f" 仍使用 {receiver.label}。"
        if settings is not None:
            if not ok:
                settings.shortcut_editors[key].set_shortcut_label(current)
            else:
                # The preference write emits option_changed synchronously.  Keep the
                # editor display authoritative after that signal chain completes,
                # especially for mouse labels that are not represented by a
                # QKeySequence.
                settings.shortcut_editors[key].set_shortcut_label(label)
            settings.shortcut_feedback[key].setText(message)

    def unregister_shortcuts() -> None:
        auto_map.stop()
        for receiver in (*hunt_hotkeys.values(), *tarkov_hotkeys.values()):
            receiver.unregister()

    def activate_shortcuts(hunt: bool) -> None:
        unregister_shortcuts()
        active = hunt_hotkeys if hunt else tarkov_hotkeys
        for key in active:
            label = preferences.options[key] if hunt else preferences.module_option("tarkov", key)
            bind_shortcut(hunt, key, label)
        auto_map.configure(hunt)
        diagnostics.sync()

    def on_module_changed(hunt: bool) -> None:
        activate_shortcuts(hunt)
        if shell is None:
            return
        if hunt:
            deactivate_radar()
        else:
            enabled = bool(preferences.module_option("tarkov", "radar_enabled"))
            if shell is not None:
                shell.set_radar_enabled(enabled)
            if enabled:
                activate_radar()

    # ------------------------------------------------------------ 偏好变更与生命周期
    def restart_watcher() -> None:
        was_running = radar_watcher.running
        if was_running:
            radar_watcher.stop()
        radar_watcher.directory = screenshot_directory()
        radar_model.reset_position()
        if was_running:
            radar_watcher.start()
            radar_model.set_directory_available(radar_watcher.available)

    def on_module_option_changed(module: str, key: str) -> None:
        if module != "tarkov":
            return
        if key == "position_timeout_s":
            radar_model.set_position_timeout(
                int(preferences.module_option("tarkov", "position_timeout_s"))
            )
        elif key == "screenshot_dir":
            restart_watcher()
        elif key.startswith("overlay."):
            radar_overlay.update()

    def update_theme(key: str) -> None:
        if key != "theme":
            return
        palette = PALETTES[preferences.options["theme"]]
        app.setStyleSheet(stylesheet(preferences.options["theme"]))
        if shell is not None:
            radar_overlay.set_palette(palette)
            shell.sync_icons(palette)

    cleanup = None

    def request_cleanup():
        nonlocal cleanup
        from .uninstall import confirm_cleanup
        from PySide6.QtWidgets import QMessageBox

        if main_window.settings.caches_busy():
            QMessageBox.information(main_window, "卸载渡鸦", "请等待缓存任务结束后再卸载。")
            return
        try:
            cleanup = confirm_cleanup(preferences.path.parent, main_window)
        except OSError as error:
            QMessageBox.warning(main_window, "无法读取缓存", str(error))
            return
        if cleanup is not None:
            app.quit()

    def shutdown() -> None:
        unregister_shortcuts()
        diagnostics.finish()
        if shell is not None:
            radar_watcher.stop()
            if radar_overlay.editing:
                radar_overlay.lock()
            radar_overlay.hide_radar()
        main_window.remember_position()
        floating.remember_position()
        preferences.save()

    main_window.settings.uninstall_button.clicked.connect(request_cleanup)
    main_window.window_button.clicked.connect(show_floating)
    floating.window_button.clicked.connect(floating.hide)
    preferences.option_changed.connect(update_theme)
    if shell is not None:
        preferences.module_option_changed.connect(on_module_option_changed)
        radar_overlay.close_requested.connect(lambda: toggle_radar(False))
        shell.radar_toggled.connect(toggle_radar)
        shell.edit_overlay_requested.connect(open_overlay_editor)
        mode_combo = shell.overlay_mode_combo
        mode_combo.setCurrentIndex(mode_combo.findData(radar_overlay.mode))
        mode_combo.currentIndexChanged.connect(lambda _: radar_overlay.set_mode(mode_combo.currentData()))
        radar_overlay.mode_changed.connect(lambda mode: mode_combo.setCurrentIndex(mode_combo.findData(mode)))
        shell.shortcut_requested.connect(lambda key, label: bind_shortcut(False, key, label))
        shell.set_radar_enabled(bool(preferences.module_option("tarkov", "radar_enabled")))
    main_window.settings.shortcut_requested.connect(lambda label: bind_shortcut(True, "hotkey", label))
    main_window.settings.overlay_shortcut_requested.connect(
        lambda label: bind_shortcut(True, "overlay_hotkey", label)
    )
    main_window.settings.overlay_edit_shortcut_requested.connect(
        lambda label: bind_shortcut(True, "overlay_edit_hotkey", label)
    )
    main_window.settings.map_shortcut_requested.connect(
        lambda key, label: bind_shortcut(True, key, label)
    )
    main_window.module_changed.connect(on_module_changed)
    on_module_changed(main_window.hunt_selected)
    app.aboutToQuit.connect(shutdown)
    intro = StartupIntro(main_window, PALETTES[preferences.options["theme"]])
    main_window.show()
    intro.play()
    if update_marker:
        def confirm_started_update() -> None:
            helper = confirm_update(Path(update_marker))
            QTimer.singleShot(5000, lambda: cleanup_helper(helper))
        QTimer.singleShot(1500, confirm_started_update)
    QTimer.singleShot(AUTO_CHECK_DELAY_MS, request_background_update_check)
    if preferences.options["show_on_start"]:
        show_floating()
    if preferences.options["auto_cache"]:
        cache.start(section for section in cache.groups if section not in cache.saved)
    try:
        result = app.exec()
        if cleanup is not None:
            from .uninstall import finish_cleanup
            return finish_cleanup(*cleanup, integrated=True)
        return result
    finally:
        app.session_guard.close()


if __name__ == "__main__":
    sys.exit(main())
