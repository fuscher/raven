"""Session-only diagnostic controls for the Hunt settings page."""
import logging
from pathlib import Path

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QFileDialog

from .hotkey import auto_map_active
from .map_diagnostics import DiagnosticBatch


class DiagnosticPanel(QObject):
    def __init__(self, settings, controller, receiver):
        super().__init__(settings)
        self.settings = settings
        self.controller = controller
        self.receiver = receiver
        self.batch = None
        self.folder = None
        self.failed = False
        settings.diagnostic_toggle.clicked.connect(self.toggle)
        settings.diagnostic_export.clicked.connect(self.export_copy)
        settings.preferences.option_changed.connect(self.option_changed)
        self.sync()

    def option_changed(self, key):
        if key in ("overlay_auto_map", "overlay_hotkey"):
            if not auto_map_active(self.controller.options):
                self.finish()
            self.sync()

    def sync(self):
        recording = self.controller.diagnostics is not None
        ready = (auto_map_active(self.controller.options) and self.controller.enabled
                 and self.controller.shortcut_ready())
        self.settings.diagnostic_toggle.setEnabled((ready or recording) and not self.failed)
        self.settings.diagnostic_toggle.setText("停止并导出" if recording else "开始记录…")
        self.settings.diagnostic_export.setEnabled(self.batch is not None)
        self.settings.diagnostic_export.setText("重试导出…" if self.failed else "导出副本…")
        state = "导出失败" if self.failed else "记录中" if recording else ""
        self.settings.diagnostic_header.setText("性能诊断" + (f"  ·  {state}" if state else ""))
        if self.batch is None:
            self.settings.diagnostic_info.setText("未记录" if ready else "未记录 · 需开启自动识别并确认单键已生效")

    def choose_folder(self):
        return QFileDialog.getExistingDirectory(self.settings, "选择诊断数据导出目录",
                                                str(self.folder or Path.home()))

    def toggle(self):
        if self.controller.diagnostics is not None:
            self.finish()
            return
        if not self.controller.enabled or not self.controller.shortcut_ready() or not self.receiver.label:
            self.settings.diagnostic_info.setText("请先确认同键识别与悬浮快捷键已生效。")
            return
        folder = self.choose_folder()
        if not folder:
            return
        self.folder = Path(folder)
        self.batch = DiagnosticBatch(self.receiver)
        self.receiver.measure_edges = True
        self.controller.diagnostics = self.batch
        self.settings.diagnostic_info.setText(
            f"记录中 · 最多 {self.batch.limit} 次请求 · 自动导出至 {self.folder}")
        self.sync()

    def finish(self):
        if self.controller.diagnostics is not None:
            self.controller.detach_diagnostics()
            self.save(self.folder)

    def export_copy(self):
        folder = self.choose_folder()
        if folder and self.batch is not None:
            self.save(Path(folder))

    def save(self, folder):
        recording = self.controller.diagnostics is not None
        try:
            target = self.batch.export(folder)
        except OSError:
            logging.warning("Hunt diagnostic export failed")
            self.settings.diagnostic_header.setChecked(True)
            if not recording:
                self.failed = True
            state = "记录中" if recording else "已停止"
            message = f"{state} · 导出失败，数据仍在内存中，请在退出前改选可写目录导出。"
        else:
            self.failed = False
            state = "继续记录" if recording else "已停止"
            message = f"{state} · 已导出 {len(self.batch.requests)} 次请求至 {target}"
            if self.batch.skipped:
                message += f" · 超限未记录 {self.batch.skipped} 次"
        self.settings.diagnostic_info.setText(message)
        self.sync()
