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

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget
from raven import __main__ as entry
from raven.hotkey import HUNT_SHORTCUTS

errors = []
def check():
    try:
        windows = [w for w in app.topLevelWidgets() if isinstance(w, entry.ReferenceWindow)]
        assert len(windows) == 2
        main = next(w for w in windows if not w.compact)
        assert main.isVisible() and main.hunt_selected
        assert main.tarkov_shell is None
        assert not main.findChildren(QWidget, 'gameSwitch')
        assert not main.findChildren(QWidget, 'gameSwitchButton')
        main.select_game(1)
        assert main.hunt_selected and main.tabs.isVisible()
        main.tabs.setCurrentWidget(main.map_page)
        assert main.map_page.isVisible()
        main.window_button.click()
        assert any(w.compact and w.isVisible() for w in windows)
        assert main.preferences.set_option('theme', 'atlas')
        # Hunt currently exposes the primary window, map overlay, overlay editor,
        # and three quick-mark shortcuts. Keep this tied to the shortcut table so
        # the smoke test follows the supported Hunt edition surface.
        assert len(register.call_args_list) == len(HUNT_SHORTCUTS)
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
