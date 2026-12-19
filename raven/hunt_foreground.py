"""Observe foreground changes only while Hunt map recognition is enabled."""
import ctypes
from ctypes import wintypes as win

from PySide6.QtCore import QObject, Signal

from .foreground import ForegroundGuard


class HuntForeground(QObject):
    changed = Signal(object)
    guard = ForegroundGuard({"huntgame.exe"}, allow_self=False)
    callback_type = ctypes.WINFUNCTYPE(None, win.HANDLE, win.DWORD, win.HWND,
                                      win.LONG, win.LONG, win.DWORD, win.DWORD)

    def __init__(self, parent):
        super().__init__(parent)
        self.api = ctypes.WinDLL("user32")
        self.api.GetForegroundWindow.restype = win.HWND
        self.api.SetWinEventHook.argtypes = [win.DWORD, win.DWORD, win.HMODULE, self.callback_type,
                                             win.DWORD, win.DWORD, win.DWORD]
        self.api.SetWinEventHook.restype = win.HANDLE
        self.api.UnhookWinEvent.argtypes = [win.HANDLE]
        self.api.MonitorFromWindow.argtypes = [win.HWND, win.DWORD]
        self.api.MonitorFromWindow.restype = win.HANDLE
        self.api.MonitorFromPoint.argtypes = [win.POINT, win.DWORD]
        self.api.MonitorFromPoint.restype = win.HANDLE
        self.callback = self.callback_type(self._notify)
        self.handle = None

    def _notify(self, hook, event, hwnd, *_):
        if hook == self.handle:
            self.changed.emit(hwnd)

    def start(self):
        if not self.handle:
            # EVENT_SYSTEM_FOREGROUND, WINEVENT_OUTOFCONTEXT
            self.handle = self.api.SetWinEventHook(3, 3, None, self.callback, 0, 0, 0)
        return bool(self.handle)

    def stop(self):
        if self.handle and self.api.UnhookWinEvent(self.handle):
            self.handle = None

    def window(self):
        hwnd = self.api.GetForegroundWindow()
        cursor = win.POINT()
        if not hwnd or not self.guard.allows() or not self.api.GetCursorPos(ctypes.byref(cursor)):
            return None
        monitor = self.api.MonitorFromWindow(hwnd, 0)
        if monitor and monitor == self.api.MonitorFromPoint(cursor, 0) and hwnd == self.api.GetForegroundWindow():
            return hwnd
        return None
