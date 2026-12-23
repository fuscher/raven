"""Entry point for raven.spec -- --hunt-only."""

import sys
from pathlib import Path

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--update-probe":
        try:
            from raven.updater import probe_install
            raise SystemExit(probe_install(sys.argv[2]))
        except Exception:
            raise SystemExit(1)
    if len(sys.argv) == 3 and sys.argv[1] == "--update-worker":
        from raven.updater import run_worker
        raise SystemExit(run_worker(Path(sys.argv[2])))
    if len(sys.argv) == 3 and sys.argv[1] == "--update-confirm":
        from raven.__main__ import main
        raise SystemExit(main(hunt_only=True, update_marker=sys.argv[2]))
    if getattr(sys, "frozen", False):
        from raven.updater import recover_pending_update, wait_for_update
        root = Path(sys.executable).resolve().parent
        if not wait_for_update(root):
            raise SystemExit(1)
        recover_pending_update(root)
    if sys.argv[1:] == ["--uninstall"]:
        from raven.uninstall import uninstall
        raise SystemExit(uninstall())

    from raven.__main__ import main
    raise SystemExit(main(hunt_only=True))
