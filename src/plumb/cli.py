"""The `plumb` command. Exit codes: 0 ok, 1 stale config, 2 input error."""

import argparse
import sys
from pathlib import Path

from plumb.config.contracts import PlumbError
from plumb.config.manager import ConfigManager


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plumb")
    commands = parser.add_subparsers(dest="command", required=True)
    config = commands.add_parser("config", help="generate the import-linter configs")
    config.add_argument("--check", action="store_true", help="report a stale config; write nothing")
    config.add_argument("--root", type=Path, default=Path.cwd(), help="target repo root")
    args = parser.parse_args(argv)

    manager = ConfigManager(args.root.resolve())
    try:
        if not args.check:
            manager.generate()
            print("plumb config: wrote the import-linter configs")
            return 0
        report = manager.check()
    except PlumbError as exc:
        print(f"plumb: {exc}", file=sys.stderr)
        return 2
    if report.ok:
        print("plumb config --check: config is current")
        return 0
    for stale in report.stale:
        print(f"plumb config --check: {stale.path} is stale; run `plumb config`")
        print(stale.diff)
    return 1


if __name__ == "__main__":
    sys.exit(main())
