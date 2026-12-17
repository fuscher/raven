import ctypes
import logging
import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QKeySequenceEdit, QLineEdit, QPlainTextEdit, QTextEdit, QWidget,
)

HOTKEY_LABEL = "Ctrl+Alt+F9"
OVERLAY_HOTKEY_LABEL = "Ctrl+Alt+F10"
RADAR_SHORTCUTS = {
    "radar_toggle_hotkey": "Ctrl+Alt+F7",
    "radar_mode_hotkey": "Ctrl+Alt+F8",
    "radar_edit_hotkey": "Ctrl+Alt+F11",
}
HUNT_SHORTCUTS = {
    "hotkey": HOTKEY_LABEL,
    "overlay_hotkey": OVERLAY_HOTKEY_LABEL,
}
TARKOV_SHORTCUTS = {"overlay_hotkey": OVERLAY_HOTKEY_LABEL, **RADAR_SHORTCUTS}


def shortcut_conflicts(options, key, codes, defaults):
    return any(
        codes == shortcut_codes(options[other])
        for other in defaults if other != key
    )


logger = logging.getLogger(__name__)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000

# 不带 Ctrl / Alt 的单键用键盘钩子旁听，注册时不会独占按键。字母和数字的
# Qt 键值与虚拟键码恰好相同，其余按键在此换算。
HOOK_KEYS = {Qt.Key.Key_Tab.value: 0x09}

# 同一个单键只让一个接收者旁听，免得两个快捷键齐发。
WATCHED: dict[int, "HotkeyReceiver"] = {}


def shortcut_codes(label: str) -> tuple[int, int]:
    sequence = QKeySequence.fromString(label)
    if sequence.count() != 1:
        raise ValueError
    combo = sequence[0]
    flags = combo.keyboardModifiers()
    mod = Qt.KeyboardModifier
    if flags & (mod.MetaModifier | mod.KeypadModifier):
        raise ValueError
    modifiers = (int(bool(flags & mod.AltModifier)) |
                 2 * int(bool(flags & mod.ControlModifier)) |
                 4 * int(bool(flags & mod.ShiftModifier)))
    key = combo.key().value
    if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F11:
        return modifiers, 0x70 + key - Qt.Key.Key_F1
    if modifiers & (MOD_ALT | MOD_CONTROL) and (65 <= key <= 90 or 48 <= key <= 57):
        return modifiers, key
    if not modifiers and (65 <= key <= 90 or 48 <= key <= 57 or key in HOOK_KEYS):
        return 0, HOOK_KEYS.get(key, key)
    raise ValueError


def hooked_key(modifiers: int, key: int) -> bool:
    """无修饰键的非 F 键靠键盘钩子监听，而不是用 RegisterHotKey 独占。"""
    return modifiers == 0 and not 0x70 <= key <= 0x7A


class KeyboardHookEvent(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("extra", ctypes.c_size_t)]


class HotkeyReceiver(QWidget):
    """Own the application's global shortcuts.

    Combinations and F1–F11 are grabbed with RegisterHotKey. A bare letter,
    digit or Tab is instead watched by a low-level keyboard hook that lets the
    key through, so the game keeps receiving it while the overlay toggles.
    """

    WM_HOTKEY = 0x0312
    WM_KEYDOWN = 0x0100
    WM_KEYUP = 0x0101
    WM_SYSKEYDOWN = 0x0104
    WM_SYSKEYUP = 0x0105
    WH_KEYBOARD_LL = 13
    KEY_INJECTED = 0x10
    MODIFIER_KEYS = (0x11, 0x12, 0x10, 0x5B, 0x5C)  # Ctrl, Alt, Shift, Win
    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    def __init__(self, toggle: Callable[[], None], accept: Callable[[], bool] | None = None):
        super().__init__()
        self.toggle = toggle
        self.accept = accept
        self.handle: int | None = None
        self.user32 = None
        self.active_id = 0
        self.label = ""
        self.hook_key: int | None = None
        self.hook = None
        self.hook_proc = None
        self.pressed: set[int] = set()
        # 触发延到下一轮事件循环，避免在钩子回调里直接开关窗口。
        self.pending = QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.setInterval(0)
        self.pending.timeout.connect(self._fire)

    def _fire(self) -> None:
        if self.accept is not None:
            try:
                if not self.accept():
                    return
            except Exception:
                logger.exception("Shortcut guard failed")
                return
        self.toggle()

    def register(self, label=HOTKEY_LABEL, persist=None) -> bool:
        modifiers, key = shortcut_codes(label)
        if label == self.label and (self.handle is not None or self.hook is not None):
            return True
        if sys.platform != "win32":
            return False
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        if hooked_key(modifiers, key):
            return self._register_hook(label, key, persist)
        register = self.user32.RegisterHotKey
        register.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
        register.restype = wintypes.BOOL
        handle = int(self.winId())
        # Reserve the replacement before releasing the working shortcut.
        new_id = 2 if self.active_id == 1 else 1
        if not register(handle, new_id, modifiers | MOD_NOREPEAT, key):
            logger.warning("Could not register %s (Win32 error %s)", label, ctypes.get_last_error())
            return False
        if persist and not persist():
            self._release(handle, new_id)
            return False
        self.unregister()
        self.active_id = new_id
        self.label = label
        self.handle = handle
        return True

    def _register_hook(self, label: str, key: int, persist) -> bool:
        if WATCHED.get(key, self) is not self:
            logger.warning("%s is already watched by another shortcut", label)
            return False
        register = self.user32.RegisterHotKey
        register.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
        register.restype = wintypes.BOOL
        unregister = self.user32.UnregisterHotKey
        unregister.argtypes = (wintypes.HWND, ctypes.c_int)
        unregister.restype = wintypes.BOOL
        # 试注册一次即可探出别处已占用的单键，随即释放。
        if register(None, 0, MOD_NOREPEAT, key):
            unregister(None, 0)
        else:
            logger.warning("%s is taken elsewhere (Win32 error %s)", label, ctypes.get_last_error())
            return False
        had_hook = self.hook is not None
        if not self._watch():
            return False
        if persist and not persist():
            if not had_hook:
                self._unwatch()
            return False
        self.pending.stop()
        self.pressed.clear()
        if self.handle is not None:
            self._release(self.handle, self.active_id)
            self.handle = None
        if WATCHED.get(self.hook_key) is self:
            del WATCHED[self.hook_key]
        self.hook_key = key
        WATCHED[key] = self
        self.label = label
        return True

    def _watch(self) -> bool:
        if self.hook is not None:
            return True
        if self.hook_proc is None:
            self.hook_proc = self.HOOKPROC(self._on_key)
        set_hook = self.user32.SetWindowsHookExW
        set_hook.argtypes = (ctypes.c_int, self.HOOKPROC, wintypes.HMODULE, wintypes.DWORD)
        set_hook.restype = wintypes.HHOOK
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        module = kernel32.GetModuleHandleW(None)
        self.hook = set_hook(self.WH_KEYBOARD_LL, self.hook_proc, module, 0)
        call_next = self.user32.CallNextHookEx
        call_next.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        call_next.restype = ctypes.c_ssize_t
        if not self.hook:
            logger.warning("Could not install shortcut hook (Win32 error %s)", ctypes.get_last_error())
            self.hook = None
            return False
        return True

    def _unwatch(self) -> None:
        if self.hook is not None:
            unhook = self.user32.UnhookWindowsHookEx
            unhook.argtypes = (wintypes.HHOOK,)
            unhook.restype = wintypes.BOOL
            unhook(self.hook)
            self.hook = None
        if WATCHED.get(self.hook_key) is self:
            del WATCHED[self.hook_key]
        self.hook_key = None
        self.pressed.clear()

    def unregister(self) -> None:
        self.pending.stop()
        if self.handle is not None:
            self._release(self.handle, self.active_id)
        self._unwatch()
        self.handle = None
        self.label = ""

    def _release(self, handle, identifier):
        unregister = self.user32.UnregisterHotKey
        unregister.argtypes = (wintypes.HWND, ctypes.c_int)
        unregister.restype = wintypes.BOOL
        unregister(handle, identifier)

    @staticmethod
    def typing() -> bool:
        """真实输入中：焦点在文本框或快捷键录入框里时，裸键应当照常打字而不是切图层。"""
        focus = QApplication.focusWidget()
        if focus is None:
            return False
        return isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox, QKeySequenceEdit))

    def _modifiers_down(self) -> bool:
        hold = self.user32.GetAsyncKeyState
        hold.argtypes = (ctypes.c_int,)
        hold.restype = wintypes.SHORT
        return any(hold(key) & 0x8000 for key in self.MODIFIER_KEYS)

    def _on_key(self, code, message, event):
        try:
            if code >= 0:
                info = KeyboardHookEvent.from_address(int(event))
                if message in (self.WM_KEYUP, self.WM_SYSKEYUP):
                    self.pressed.discard(info.vkCode)
                elif message in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN):
                    if info.vkCode == self.hook_key and not info.flags & self.KEY_INJECTED:
                        # 系统没有 MOD_NOREPEAT，长按的重复消息要自己滤掉。
                        repeated = info.vkCode in self.pressed
                        self.pressed.add(info.vkCode)
                        if not repeated and not self._modifiers_down() and not self.typing():
                            self.pending.start()
            return self.user32.CallNextHookEx(self.hook, code, message, event)
        except Exception:
            logger.exception("Could not handle a global shortcut key")
            return 0

    def nativeEvent(self, event_type, message):
        if self.handle is not None and event_type == b"windows_generic_MSG":
            native = wintypes.MSG.from_address(int(message))
            if native.message == self.WM_HOTKEY and native.wParam == self.active_id:
                self._fire()
                return True, 0
        return super().nativeEvent(event_type, message)
