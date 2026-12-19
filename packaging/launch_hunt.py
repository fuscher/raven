"""Entry point for raven.spec -- --hunt-only."""

import sys

if __name__ == "__main__":
    if sys.argv[1:] == ["--uninstall"]:
        from raven.uninstall import uninstall
        raise SystemExit(uninstall())

    from raven.__main__ import main
    raise SystemExit(main(hunt_only=True))
