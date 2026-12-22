"""Allow `python -m repo_manager`."""

from repo_manager.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
