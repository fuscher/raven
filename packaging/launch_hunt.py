"""Entry point for raven.spec -- --hunt-only."""

import sys
from pathlib import Path

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--update-worker":
        from raven.updater import run_worker
        raise SystemExit(run_worker(Path(sys.argv[2])))
    if len(sys.argv) == 3 and sys.argv[1] == "--update-confirm":
        from raven.__main__ import main
        raise SystemExit(main(hunt_only=True, update_marker=sys.argv[2]))
    if getattr(sys, "frozen", False):
        from raven.updater import recover_pending_update
        recover_pending_update(Path(sys.executable).resolve().parent)
    if sys.argv[1:] == ["--uninstall"]:
        from raven.uninstall import uninstall
        raise SystemExit(uninstall())

    from raven.__main__ import main
    raise SystemExit(main(hunt_only=True))
