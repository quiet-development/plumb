"""The `plumb` command.

Exit codes: 0 ok; 1 a finding: a stale config (`config --check`), a forbidden import
(`imports`), a broken contract (`check`), or a finding that is not a match (`conformance`);
2 a refusal: input the check can't evaluate (T2-D39). A contract or service that is not
checked is not a finding (T2-D47).
"""

import argparse
import os
import sys
from pathlib import Path

from plumb.config.manager import ConfigManager
from plumb.conformance.manager import ConformanceManager
from plumb.imports.contracts import ImportsReport, RulesReport, Site
from plumb.imports.manager import ImportsManager
from plumb.inputs.contracts import PlumbError

RULES = {
    "composition-rules": "importlinter.composition.toml",
    "edge-rules": "importlinter.edges.toml",
}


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
    imports = commands.add_parser(
        "imports",
        help="the import-direction step's own rules, run before lint-imports",
    )
    imports.add_argument("--root", type=Path, default=Path.cwd(), help="target repo root")
    imports.add_argument(
        "--python-path", default="src", help="the root package's folder, relative to --root"
    )
    check_text = (
        "the import-direction check: lint-imports on the composition or edge rules. Both rules "
        "first run the refusals (exit 2) of `plumb imports`, and refuse (exit 2) a lint-imports "
        "run that prints no contracts summary; only composition-rules also reports escaping and "
        "dynamic imports (exit 1)"
    )
    check = commands.add_parser("check", help=check_text, description=check_text)
    check.add_argument("rules", choices=sorted(RULES), help="which rules")
    check.add_argument("--root", type=Path, default=Path.cwd(), help="target repo root")
    check.add_argument(
        "--python-path", default="src", help="the root package's folder, relative to --root"
    )
    args = parser.parse_args(argv)
    if args.command in ("check", "imports") and os.pathsep in args.python_path:
        # Until v0.5.0 the input was lint-imports' PYTHONPATH, which may list folders. Only the
        # input is checked: a folder plumb finds itself (conformance) may hold `:` in its path.
        print(
            f"plumb: python-path {args.python_path!r}: one folder, the one that holds the root "
            "package; plumb runs lint-imports in it",
            file=sys.stderr,
        )
        return 2
    if args.command == "check":
        return _check(args.root.resolve(), args.python_path, args.rules)
    if args.command == "imports":
        return _imports(args.root.resolve(), args.python_path)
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


def _imports(root: Path, python_path: str, refusals_only: bool = False) -> int:
    try:
        report = ImportsManager(root, python_path).check(findings=not refusals_only)
    except PlumbError as exc:
        print(f"plumb: {exc}", file=sys.stderr)
        return 2
    if refusals_only:
        if report.refused:
            report = ImportsReport(report.package_dir, report.refusals, (), ())
        else:
            return 0
    for line in _imports_lines(report):
        print(f"plumb imports: {line}")
    return 2 if report.refused else 0 if report.ok else 1


def _check(root: Path, python_path: str, rules: str) -> int:
    """A refusal (exit 2) from `plumb imports` stops before lint-imports, which can't evaluate
    the tree. A finding (exit 1) lets lint-imports run, so one run shows both causes."""
    # Both rules run the refusals, which make the skip of an unbuilt package safe (T2-D36 (2));
    # only composition-rules reports the forbidden imports, so each finding has one job.
    step = _imports(root, python_path, refusals_only=rules == "edge-rules")
    if step == 2:
        return 2
    try:
        report = ImportsManager(root, python_path).lint(RULES[rules])
    except PlumbError as exc:
        print(f"plumb: {exc}", file=sys.stderr)
        return 2
    print(report.lint.output, end="")
    for line in _check_lines(report):
        print(f"plumb check: {line}")
    return 1 if report.lint.code else step


def _check_lines(report: RulesReport) -> list[str]:
    return [
        f"not checked (not a finding): {s.contract}: {s.module} is not in the import graph; "
        "its contract applies once the package is built"
        for s in report.not_checked
    ]


def _imports_lines(report: ImportsReport) -> list[str]:
    if report.ok:
        return [
            (
                "no unread file, unplaced, unlisted or ambiguous module, escaping import or "
                "dynamic import"
            )
        ]
    lines = []
    if report.refused:
        lines.append("refusal (exit 2): the import-direction check can't evaluate this tree")
    lines += report.refusals.lines()
    lines += [_escaping_line(report.package_dir, s) for s in report.escaping_imports]
    lines += [
        f"dynamic import ({s.name}) at {s.path}:{s.line}: use an import statement "
        "(a forbidden import; no exemption allows it)"
        for s in report.dynamic_imports
    ]
    return lines


def _escaping_line(package_dir: str, site: Site) -> str:
    """Eric (2026-12-18, section 4): one shape for every escaping import; the remedy line only
    when the walk crossed a folder with no `__init__.py`, and never "add `__init__.py`"."""
    named = site.names
    assert named is not None
    if named.path == package_dir or named.path.startswith(f"{package_dir}/"):
        return (
            f"escaping import: `{site.path}:{site.line}` `{site.name}` names `{named.path}`, "
            f"inside `{package_dir}/` by a name lint-imports doesn't read (a forbidden import; "
            f"no exemption allows it). Import it as `{named.module}`."
        )
    line = (
        f"escaping import: `{site.path}:{site.line}` `{site.name}` names `{named.path}`, "
        f"outside `{package_dir}/` (a forbidden import; no exemption allows it)."
    )
    if named.bare_folder:
        line += (
            f" If `{named.bare_name}` is meant to name an installed package, rename the "
            f"repository folder `{named.bare_folder}/`; otherwise the import is the defect. "
            "Adding `__init__.py` does not fix this."
        )
    return line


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
