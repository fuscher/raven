"""Non-modal background updates for the launcher-managed Hunt editions."""
import logging
import shutil
from queue import Empty, SimpleQueue
from threading import Event, Thread

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from . import __version__
from .dialogs import MessageDialog
from .foreground import foreground_process_name
from .update_checker import AUTO_CHECK_DELAY_MS, UpdateChecker, should_suppress_update
from .updater import MAX_PACKAGE_BYTES, UpdateError
from .version_package import launch_prepared, portable_install, prepare_update


def playing():
    return foreground_process_name() == "huntgame.exe"


def supported(info):
    # Automatic installation is limited to this repository's versioned Hunt assets.
    base = f"https://github.com/fuscher/raven/releases/download/v{info.version}-hunt/"
    return (info.download_url == base + f"RAVEN-{info.version}-Package.zip"
            and bool(info.sha256) and 0 < (info.download_size or 0) <= MAX_PACKAGE_BYTES)


class Preparation:
    """The worker never touches Qt objects. Only the GUI thread accepts a completed job."""
    def __init__(self, info, root):
        self.events = SimpleQueue()
        self.stop = Event()
        self.accepted = Event()
        self.info = info
        self.root = root
        self.paused = False
        self.percent = -1
        self.thread = Thread(target=self.run, daemon=True, name="RAVEN-update")

    def checkpoint(self):
        while not self.stop.is_set() and playing():
            if not self.paused:
                self.paused = True
                self.events.put(("status", "游戏在前台，更新已暂停"))
            self.stop.wait(1)
        if self.stop.is_set():
            raise UpdateError("已取消更新")
        if self.paused:
            self.paused = False
            self.events.put(("status", "正在继续准备更新…"))

    def progress(self, count):
        percent = int(100 * count / self.info.download_size)
        if percent != self.percent:
            self.percent = percent
            self.events.put(("status", f"正在下载 {self.info.version} · {percent}%"
                             if percent < 100 else "正在校验并解压更新…"))

    def run(self):
        try:
            job = prepare_update(self.info, self.root, self.progress, self.checkpoint)
        except Exception as error:
            if not self.stop.is_set():
                logging.warning("Update preparation failed: %s", error)
                self.events.put(("error", str(error)))
            return
        self.events.put(("ready", job))
        self.stop.wait()
        if not self.accepted.is_set():
            shutil.rmtree(job.parent, ignore_errors=True)


class UpdateController(QObject):
    def __init__(self, window, preferences):
        super().__init__(window)
        self.window = window
        self.settings = window.settings
        self.preferences = preferences
        self.options = preferences.options
        self.install_dir = portable_install()
        self.checker = UpdateChecker(self, last_check_at=self.options["update_last_check_at"],
                                     etag=self.options["update_etag"],
                                     manifest_cache=self.options["update_manifest_cache"])
        self.manual = False
        self.task = None
        self.ready = None
        self.restart = False
        self.closed = False
        self.session_ending = False
        QApplication.instance().commitDataRequest.connect(self.end_session)
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.poll)
        self.background = QTimer(self)
        self.background.setSingleShot(True)
        self.background.timeout.connect(self.automatic_check)
        self.checker.metadata_changed.connect(self.save_metadata)
        self.checker.update_available.connect(self.available)
        self.checker.up_to_date.connect(lambda _: self.finished("已是最新版本"))
        self.checker.failed.connect(lambda error: self.finished(f"检查更新失败：{error}"))
        self.settings.check_updates_requested.connect(self.clicked)
        preferences.option_changed.connect(self.option_changed)
        pending = self.options["update_expected"]
        if pending and self.install_dir:
            self.options["update_expected"] = ""
            preferences.save()
            if pending != __version__:
                self.settings.set_update_status("上次更新未完成，请检查更新或手动下载。")
                return
        self.background.start(AUTO_CHECK_DELAY_MS)

    def end_session(self, *_):
        self.session_ending = True

    def save_metadata(self, timestamp, etag, manifest):
        self.options.update(update_last_check_at=timestamp, update_etag=etag, update_manifest_cache=manifest)
        self.preferences.save()

    def option_changed(self, key):
        if key != "update_mode":
            return
        self.cancel()
        self.background.stop()
        if self.options["update_mode"] != "manual":
            self.background.start(AUTO_CHECK_DELAY_MS)

    def automatic_check(self):
        if self.closed or self.task or self.options["update_mode"] == "manual":
            return
        if playing():
            self.background.start(30000)
        elif self.checker.check():
            self.manual = False
            self.settings.set_update_checking(True)

    def finished(self, text):
        self.settings.set_update_checking(False)
        self.settings.set_update_status(text)

    def clicked(self):
        if self.ready:
            if playing():
                self.finished("游戏进行中，将在退出渡鸦后更新")
                return
            self.restart = True
            QApplication.instance().quit()
        elif self.task:
            self.cancel()
        elif self.checker.check(force=True):
            self.manual = True
            self.settings.set_update_checking(True)

    def available(self, info):
        if self.closed or self.task:
            return
        manual = self.manual
        self.manual = False
        if not manual and self.options["update_mode"] == "manual":
            self.finished("")
            return
        if should_suppress_update(info.version, self.options["update_skipped_version"], manual=manual):
            self.finished(f"已忽略版本 {info.version}")
            return
        self.finished(f"发现新版本 {info.version}")
        can_prepare = self.install_dir and supported(info)
        if manual:
            if playing() or not self.window.isActiveWindow():
                return
            action = "下载并在退出时更新" if can_prepare else "前往下载"
            notes = "\n".join(f"• {note}" for note in info.notes)
            dialog = MessageDialog(self.window, "发现更新", f"RAVEN {info.version}\n\n{notes}",
                                   icon="info", buttons=(("忽略此版本", "destructive"),
                                   ("稍后提醒", "reject"), (action, "accept")), default="accept")
            dialog.exec()
            choice = dialog.clicked_role
            dialog.deleteLater()
            if choice == "destructive":
                self.preferences.set_option("update_skipped_version", info.version)
                self.finished(f"已忽略版本 {info.version}")
            if choice != "accept" or self.closed:
                return
            if not can_prepare:
                if not playing():
                    QDesktopServices.openUrl(QUrl(info.release_page))
                return
        elif self.options["update_mode"] != "auto" or not can_prepare:
            return
        self.task = Preparation(info, self.install_dir)
        self.settings.check_updates_button.setText("取消下载")
        self.finished("正在准备更新…")
        self.task.thread.start()
        self.timer.start()

    def poll(self):
        if not self.task or self.ready:
            return
        try:
            while True:
                event, value = self.task.events.get_nowait()
                if event == "status":
                    self.finished(value)
                elif event == "ready":
                    self.ready = value
                    self.timer.stop()
                    self.finished(f"{self.task.info.version} 已就绪，将在退出时更新")
                    self.settings.check_updates_button.setText("重启更新")
                    return
                else:
                    self.cancel()
                    self.finished(f"更新未完成：{value}")
                    return
        except Empty:
            return

    def cancel(self):
        self.timer.stop()
        if self.task:
            self.task.stop.set()
            self.task = None
            self.ready = None
            self.settings.check_updates_button.setText("检查更新")
            self.finished("已取消本次更新")

    def shutdown(self, allow_install):
        self.closed = True
        self.background.stop()
        self.poll()
        if self.ready and allow_install and not self.session_ending:
            self.options["update_expected"] = self.task.info.version
            self.preferences.save()
            if launch_prepared(self.ready, restart=self.restart and not playing()):
                self.task.accepted.set()
                self.task.stop.set()
                return
        task = self.task
        if task and not self.ready and allow_install:
            # Retry interrupted auto-downloads on the next launch.
            self.options["update_last_check_at"] = 0.0
            self.preferences.save()
        self.cancel()
        if task:
            task.thread.join(timeout=0.15)
