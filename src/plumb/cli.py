"""The `plumb` command.

Exit codes: 0 ok; 1 a stale config (`config --check`) or a finding that is not a match
(`conformance`); 2 an input error.
"""

import argparse
import sys
from pathlib import Path

from plumb.config.manager import ConfigManager
from plumb.conformance.manager import ConformanceManager
from plumb.inputs.contracts import PlumbError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plumb")
    commands = parser.add_subparsers(dest="command", required=True)
    config = commands.add_parser("config", help="generate the import-linter configs")
    config.add_argument("--check", action="store_true", help="report a stale config; write nothing")
    config.add_argument("--root", type=Path, default=Path.cwd(), help="target repo root")
    conformance = commands.add_parser(
        "conformance", help="compare one cleared design document with the code"
    )
    conformance.add_argument("document", help="the document's path from the target repo root")
    conformance.add_argument("--root", type=Path, default=Path.cwd(), help="target repo root")
    conformance.add_argument("--json", type=Path, help="also write the JSON record to this file")
    args = parser.parse_args(argv)
    if args.command == "conformance":
        return _conformance(args.root.resolve(), args.document, args.json)
    return _config(args.root.resolve(), args.check)


def _config(root: Path, check: bool) -> int:
    manager = ConfigManager(root)
    try:
        if not check:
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


def _conformance(root: Path, document: str, json_path: Path | None) -> int:
    try:
        result = ConformanceManager(root).check(document)
    except PlumbError as exc:
        print(f"plumb: {exc}", file=sys.stderr)
        return 2
    if json_path:
        try:
            json_path.write_text(result.json, encoding="utf-8")
        except OSError as exc:
            print(f"plumb: can't write --json {json_path}: {exc.strerror}", file=sys.stderr)
            return 2
    print(result.markdown)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
