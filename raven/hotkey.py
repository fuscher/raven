import ctypes
import logging
import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QWidget

HOTKEY_LABEL = "Ctrl+Alt+F9"
OVERLAY_HOTKEY_LABEL = "Ctrl+Alt+F10"
logger = logging.getLogger(__name__)


def shortcut_codes(label: str) -> tuple[int, int]:
    sequence = QKeySequence.fromString(label)
    if sequence.count() != 1:
        raise ValueError
    combo = sequence[0]
    flags = combo.keyboardModifiers()
    mod = Qt.KeyboardModifier
    if flags & ~(mod.ControlModifier | mod.AltModifier | mod.ShiftModifier):
        raise ValueError
    modifiers = (int(bool(flags & mod.AltModifier)) |
                 2 * int(bool(flags & mod.ControlModifier)) |
                 4 * int(bool(flags & mod.ShiftModifier)))
    key = combo.key().value
    if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F11:
        return modifiers, 0x70 + key - Qt.Key.Key_F1
    if modifiers & 3 and (65 <= key <= 90 or 48 <= key <= 57):
        return modifiers, key
    raise ValueError


class HotkeyReceiver(QWidget):
    """Keep a dedicated window handle for the application's global shortcut."""

    WM_HOTKEY = 0x0312

    def __init__(self, toggle: Callable[[], None]):
        super().__init__()
        self.toggle = toggle
        self.handle: int | None = None
        self.user32 = None
        self.active_id = 0
        self.label = ""

    def register(self, label=HOTKEY_LABEL, persist=None) -> bool:
        modifiers, key = shortcut_codes(label)
        if self.handle is not None and label == self.label:
            return True
        if sys.platform != "win32":
            return False
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        register = self.user32.RegisterHotKey
        register.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
        register.restype = wintypes.BOOL
        handle = int(self.winId())
        # Reserve the replacement before releasing the working shortcut.
        new_id = 2 if self.active_id == 1 else 1
        if not register(handle, new_id, modifiers | 0x4000, key):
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

    def unregister(self) -> None:
        if self.handle is None:
            return
        self._release(self.handle, self.active_id)
        self.handle = None
        self.label = ""

    def _release(self, handle, identifier):
        unregister = self.user32.UnregisterHotKey
        unregister.argtypes = (wintypes.HWND, ctypes.c_int)
        unregister.restype = wintypes.BOOL
        unregister(handle, identifier)

    def nativeEvent(self, event_type, message):
        if self.handle is not None and event_type == b"windows_generic_MSG":
            native = wintypes.MSG.from_address(int(message))
            if native.message == self.WM_HOTKEY and native.wParam == self.active_id:
                self.toggle()
                return True, 0
        return super().nativeEvent(event_type, message)
