"""PyInstaller 入口：包内使用相对导入，需在顶层脚本中调用 main。"""

import sys
from pathlib import Path

if __name__ == "__main__":
    # Only the legacy --dual-game spec freezes this launcher.
    hunt_only = not getattr(sys, "frozen", False)
    if len(sys.argv) == 3 and sys.argv[1] == "--update-worker":
        from raven.updater import run_worker
        raise SystemExit(run_worker(Path(sys.argv[2])))
    if len(sys.argv) == 3 and sys.argv[1] == "--update-confirm":
        from raven.__main__ import main
        sys.exit(main(hunt_only=hunt_only, update_marker=sys.argv[2]))
    if getattr(sys, "frozen", False):
        from raven.updater import recover_pending_update
        recover_pending_update(Path(sys.executable).resolve().parent)
    from raven.__main__ import main
    sys.exit(main(hunt_only=hunt_only))
