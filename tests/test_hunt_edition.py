"""Exercise the dedicated launcher in isolation from personal settings and shortcuts."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class HuntEditionTests(unittest.TestCase):
    def test_hunt_launcher_with_saved_radar_configuration(self):
        result = subprocess.run(
            [sys.executable, "-B", "-c", _SMOKE],
            cwd=Path(__file__).resolve().parents[1],
            env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
            capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))


_SMOKE = """
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QWidget
from raven import __main__ as entry
from raven.hotkey import HUNT_SHORTCUTS

class StartupWindows(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.shown = []
        app.installEventFilter(self)

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Show and isinstance(widget, QWidget) and widget.isWindow():
            self.shown.append(type(widget).__name__)
        return False


errors = []
def check():
    try:
        windows = [w for w in app.topLevelWidgets() if isinstance(w, entry.ReferenceWindow)]
        assert startup.shown == ["ReferenceWindow"], startup.shown
        assert len(windows) == 1
        main = windows[0]
        assert main.isVisible() and main.hunt_selected
        assert main.tarkov_shell is None
        assert not main.findChildren(QWidget, 'gameSwitch')
        assert not main.findChildren(QWidget, 'gameSwitchButton')
        main.select_game(1)
        assert main.hunt_selected and main.tabs.isVisible()
        main.tabs.setCurrentWidget(main.map_page)
        assert main.map_page.isVisible()
        assert main.header.actions is None
        assert {call.args[0] for call in register.call_args_list} == set(HUNT_SHORTCUTS.values())
        assert len(register.call_args_list) == 5
        assert main.preferences.set_option('theme', 'atlas')
        assert not any(n.startswith(('raven.tarkov', 'raven.radar', 'raven.watcher')) for n in sys.modules)
    except BaseException as exc:
        errors.append(exc)
    finally:
        app.quit()

with TemporaryDirectory() as tmp:
    prefs = entry.Preferences(Path(tmp) / 'preferences.json')
    prefs.options.update(auto_cache=False, cache_dir=str(Path(tmp)/'cache'))
    prefs.modules['tarkov']['radar_enabled'] = True
    assert prefs.save()
    app = entry.QApplication([])
    startup = StartupWindows(app)
    app.session_guard = Mock()
    with patch.object(entry, 'QApplication', return_value=app), \
         patch.object(entry, 'start_instance', return_value=True), \
         patch.object(entry.QStandardPaths, 'writableLocation', return_value=tmp), \
         patch.object(entry.HotkeyReceiver, 'register', return_value=True) as register:
        QTimer.singleShot(100, check)
        assert entry.main(hunt_only=True) == 0
    if errors:
        raise errors[0]
    app.session_guard.close.assert_called_once()
    restored = entry.Preferences(prefs.path)
    assert restored.modules['tarkov']['radar_enabled']
    assert restored.options['theme'] == 'atlas'
"""
