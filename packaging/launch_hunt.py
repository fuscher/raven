"""Entry point for raven.spec -- --hunt-only."""

import sys

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--update-probe":
        try:
            from raven.updater import probe_install
            raise SystemExit(probe_install(sys.argv[2]))
        except Exception:
            raise SystemExit(1)
    if sys.argv[1:] == ["--uninstall"]:
        from raven.uninstall import uninstall
        raise SystemExit(uninstall())

    from raven.__main__ import main
    raise SystemExit(main(hunt_only=True))
