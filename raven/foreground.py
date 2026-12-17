"""前台窗口进程查询与快捷键守卫。"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from typing import Callable

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def current_process_name() -> str:
    """返回当前进程的可执行文件名（小写），失败时返回空串。"""

    try:
        return os.path.basename(sys.executable).lower()
    except Exception:
        return ""


def foreground_process_name() -> str | None:
    """返回前台窗口所属进程的可执行文件名（小写），无法获取时返回 None。"""

    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return None
        try:
            buffer = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buffer))
            if not kernel32.QueryFullProcessImageNameW(
                handle, 0, buffer, ctypes.byref(size)
            ):
                return None
            return os.path.basename(buffer.value).lower()
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None


class ForegroundGuard:
    """限制快捷键仅在指定进程（或 RAVEN 自身）位于前台时生效。"""

    def __init__(
        self,
        process_names: frozenset[str] | set[str] = frozenset(),
        *,
        allow_self: bool = True,
    ):
        self.process_names = frozenset(name.lower() for name in process_names)
        self.allow_self = allow_self

    def allows(self, probe: Callable[[], str | None] = foreground_process_name) -> bool:
        try:
            name = probe()
        except Exception:
            return False
        if not name:
            return False
        name = name.lower()
        if self.allow_self and name == current_process_name():
            return True
        return name in self.process_names
