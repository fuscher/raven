# -*- mode: python ; coding: utf-8 -*-
import argparse
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
edition = parser.add_mutually_exclusive_group()
edition.add_argument("--hunt-only", action="store_true")
edition.add_argument("--dual-game", action="store_true", help="legacy development build")
parser.add_argument("--single-file", action="store_true")
options = parser.parse_args()
HUNT_ONLY = not options.dual_game

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "scripts"))
from windows_runtime import microsoft_runtime
from prepare_licenses import HUNT_DATA_FILES
sys.path.pop(0)

EXCLUDES = [
    "tkinter",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtBluetooth",
    "PySide6.QtPositioning",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtSensors",
    "PySide6.QtTest",
    "PySide6.QtHelp",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    "PySide6.QtSql",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtDBus",
    "PySide6.QtXml",
    "PySide6.QtConcurrent",
    "PySide6.QtPrintSupport",
]

entry = ROOT / "launcher.py"
game_data = []
data_dir = ROOT / "raven" / "data"
if HUNT_ONLY:
    entry = ROOT / "packaging" / "launch_hunt.py"
    game_data.extend((str(data_dir / name), "raven/data") for name in HUNT_DATA_FILES)
    EXCLUDES.extend([
        "raven.tarkov_shell", "raven.tarkov_map_view", "raven.radar_model",
        "raven.radar_overlay", "raven.radar_paint", "raven.basemap",
        "raven.calibration", "raven.watcher", "raven.screenshot_name",
    ])
else:
    game_data.append((str(data_dir / "*.json"), "raven/data"))
    game_data.append((str(ROOT / "assets" / "tarkov"), "assets/tarkov"))

a = Analysis(
    [str(entry)],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "licenses" / "*.txt"), "licenses"),
        *((str(ROOT / name), ".") for name in ("LICENSE", "ATTRIBUTION.md", "THIRD_PARTY_NOTICES.md")),
        (str(ROOT / "raven" / "assets"), "raven/assets"),
        *game_data,
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

# 应用未使用 PDF/QML/Quick/虚拟键盘等 Qt 组件，剔除以减小体积
DROP_FILES = {
    "PySide6/opengl32sw.dll",  # optional software OpenGL renderer, unused by Widgets
    "PySide6/Qt6Pdf.dll",
    "PySide6/Qt6Qml.dll",
    "PySide6/Qt6QmlMeta.dll",
    "PySide6/Qt6QmlModels.dll",
    "PySide6/Qt6QmlWorkerScript.dll",
    "PySide6/Qt6Quick.dll",
    "PySide6/Qt6QuickControls2.dll",
    "PySide6/Qt6VirtualKeyboard.dll",
}
DROP_PREFIXES = (
    "PySide6/translations/",
)
DROP_SUFFIXES = (
    "platforminputcontexts/qtvirtualkeyboardplugin.dll",
    "imageformats/qpdf.dll",
)

def _keep(entry):
    dest = entry[0].replace("\\", "/")
    return (not (HUNT_ONLY and microsoft_runtime(dest))
            and dest != "raven/assets/raven-a-refined.ico"
            and dest not in DROP_FILES
            and not dest.startswith(DROP_PREFIXES)
            and not dest.endswith(DROP_SUFFIXES))

a.binaries = [e for e in a.binaries if _keep(e)]
a.datas = [e for e in a.datas if _keep(e)]

exe = EXE(
    pyz,
    a.scripts,
    *([a.binaries, a.datas] if options.single_file else []),
    exclude_binaries=not options.single_file,
    name="RAVEN",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "raven" / "assets" / "raven-relief.ico"),
)

if not options.single_file:
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="RAVEN",
    )
