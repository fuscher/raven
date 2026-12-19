"""Windows session guard shared by portable builds and source launches."""
import ctypes
from ctypes import wintypes as win

from PySide6.QtCore import QCoreApplication

MUTEX_NAME = r"Local\RAVEN.fuscher.desktop.1"
OVERLAY_TITLE = "渡鸦地图悬浮层"
MAIN_TITLE = "RAVEN 渡鸦"


class SessionGuard:
    def __init__(self, name=MUTEX_NAME):
        self.name = name
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateMutexW.argtypes = [win.LPVOID, win.BOOL, win.LPCWSTR]
        self.api.CreateMutexW.restype = win.HANDLE
        self.api.CloseHandle.argtypes = [win.HANDLE]
        self.handle = None

    def acquire(self):
        if self.handle:
            return True
        ctypes.set_last_error(0)
        handle = self.api.CreateMutexW(None, False, self.name)
        error = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(error)
        if error == 183:  # ERROR_ALREADY_EXISTS. No ownership or waiting needed.
            self.api.CloseHandle(handle)
            return False
        self.handle = handle
        return True

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


def windows_with_title(title):
    user = ctypes.WinDLL("user32")
    user.FindWindowExW.argtypes = [win.HWND, win.HWND, win.LPCWSTR, win.LPCWSTR]
    user.FindWindowExW.restype = win.HWND
    user.IsWindowVisible.argtypes = [win.HWND]
    user.GetClassNameW.argtypes = [win.HWND, win.LPWSTR, ctypes.c_int]
    name = ctypes.create_unicode_buffer(256)
    hwnd = None
    seen = set()
    while True:
        hwnd = user.FindWindowExW(None, hwnd, None, title)
        if not hwnd or hwnd in seen:
            return
        seen.add(hwnd)
        if (user.IsWindowVisible(hwnd) and user.GetClassNameW(hwnd, name, len(name))
                and name.value.startswith("Qt")):
            yield hwnd


def start_instance(app: QCoreApplication):
    guard = SessionGuard()
    acquired = guard.acquire()
    # Portable builds predating the mutex still have the same Qt main window.
    existing = next(windows_with_title(MAIN_TITLE), None)
    if existing:
        user = ctypes.WinDLL("user32")
        user.IsIconic.argtypes = [win.HWND]
        user.ShowWindowAsync.argtypes = [win.HWND, ctypes.c_int]
        user.SetForegroundWindow.argtypes = [win.HWND]
        if user.IsIconic(existing):
            user.ShowWindowAsync(existing, 9)  # SW_RESTORE
        user.SetForegroundWindow(existing)
        guard.close()
        return False
    if not acquired:
        return False
    app.session_guard = guard
    return True
