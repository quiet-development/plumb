"""Reads an import-linter config and runs lint-imports on a copy of it. The copy is written to a
temporary file; the target's config is never changed.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import tomllib
from pathlib import Path

from plumb.imports.contracts import LintRun
from plumb.inputs.contracts import PlumbError


class LintAccess:
    def __init__(self, root: Path, python_path: str) -> None:
        self._root = root
        self._path = (root / python_path).resolve()

    def read(self, config_file: str) -> dict:
        path = self._root / config_file
        try:
            return tomllib.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise PlumbError(f"{config_file}: not found; run `plumb config`") from None
        except OSError as exc:
            raise PlumbError(f"{config_file}: can't read it: {exc.strerror}") from None
        except UnicodeDecodeError as exc:
            raise PlumbError(f"{config_file}: not UTF-8: {exc}") from None
        except tomllib.TOMLDecodeError as exc:
            raise PlumbError(f"{config_file}: not TOML: {exc}") from None

    def run(self, config: dict) -> LintRun:
        lint_imports = _lint_imports()
        with tempfile.TemporaryDirectory(prefix="plumb-check-") as folder:
            path = Path(folder) / "importlinter.toml"
            path.write_text(_toml(config), encoding="utf-8")
            # lint-imports puts its working directory first on sys.path itself, so it runs in
            # the python-path folder: the package it reads is the one plumb's refusals and skips
            # read, not a same-named one at the repo root. No PYTHONPATH, neither plumb's nor the
            # caller's: it added nothing, put a stdlib-named module there before the stdlib
            # (T2-D56, C1), and a caller's put any module on it before lint-imports' own
            # dependencies (T2-D57, P1). COLUMNS stops the report wrapping long names.
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            env["COLUMNS"] = "200"
            result = subprocess.run(
                [lint_imports, "--config", str(path), "--no-cache"],
                cwd=self._path,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        output = result.stdout + result.stderr
        return LintRun(_verdict(result.returncode, output), output)


# The summary the pinned lint-imports prints after the contracts (T2-D38 (d)).
_SUMMARY = re.compile(r"^Contracts: \d+ kept, (\d+) broken\.$", re.MULTILINE)
# One possible cause, worded as one: a config error says what to fix, a shadowing crash doesn't
# (T2-D57, P4). Nothing computes it, so plumb keeps no list of shadowed names.
_POSSIBLE_SHADOWING = (
    "If that doesn't say what to fix, one possible cause: the python-path folder holds a module "
    "named like a standard-library module or a lint-imports dependency, and lint-imports loaded "
    "it in place of its own. Rename it."
)


def _verdict(code: int, output: str) -> int:
    """1 if a contract is broken, else 0, from the summary's broken count. No summary, no verdict
    (T2-D56, C1): a crash exits 1 with a traceback, which is no broken contract; exit 0 with no
    summary is no pass. An exit code that disagrees with the summary is no verdict either
    (T2-D57, P2): exit 1 with "0 broken", or exit 0 with a broken contract."""
    summary = _summarised(output)
    if summary is None:
        # lint-imports' whole output: its last line alone can lose the subject, such as which
        # contract is misconfigured (T2-D57, P4, amending T2-D56 (C1)'s "quote the last line").
        raise PlumbError(
            "lint-imports gave no contracts summary, so no verdict. It printed:\n"
            f"{_indented(output)}\n{_POSSIBLE_SHADOWING}"
        )
    broken = int(summary.group(1)) > 0
    if broken != (code != 0):
        raise PlumbError(
            f"lint-imports' exit code ({code}) and its summary disagree, so no verdict. "
            f"Its summary: {summary.group(0)} Its last line: {_last(output)}"
        )
    return 1 if broken else 0


def _summarised(output: str) -> re.Match[str] | None:
    """The contracts summary in lint-imports' output, if it printed one."""
    return _SUMMARY.search(output)


def _indented(output: str) -> str:
    """lint-imports' output, each line indented two spaces, or `  (no output)`."""
    return textwrap.indent(output.strip("\n"), "  ") if output.strip() else "  (no output)"


def _last(output: str) -> str:
    """lint-imports' last non-empty line, quoted when its exit code and summary disagree."""
    lines = [line for line in output.splitlines() if line.strip()]
    return lines[-1].strip() if lines else "(no output)"


def _lint_imports() -> str:
    """The lint-imports of plumb's own environment: the version plumb pins (T2-D38 (d))."""
    beside = Path(sys.executable).parent / "lint-imports"
    found = str(beside) if beside.is_file() else shutil.which("lint-imports")
    if not found:
        raise PlumbError("lint-imports is not installed beside plumb")
    return found


def _toml(config: dict) -> str:
    """The tables import-linter reads: `[tool.importlinter]` and its contracts. Values are
    strings, booleans and lists of strings."""
    settings = config["tool"]["importlinter"]
    lines = ["[tool.importlinter]"]
    lines += [f"{k} = {_value(v)}" for k, v in settings.items() if k != "contracts"]
    for contract in settings.get("contracts", []):
        lines += ["", "[[tool.importlinter.contracts]]"]
        lines += [f"{k} = {_value(v)}" for k, v in contract.items()]
    return "\n".join(lines) + "\n"


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return "[" + ", ".join(_string(v) for v in value) + "]"
    raise PlumbError(f"import-linter config: plumb can't copy the value {value!r}")


_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


def _string(value: str) -> str:
    """A TOML basic string. Not json.dumps: it writes an astral char as a surrogate pair, which
    TOML refuses. Each char is written as it is except `"`, `\\` and a control char (U+0000 to
    U+001F and DEL), which TOML allows only escaped (the eighth review of 066a8c2, F3)."""
    return '"' + "".join(_ESCAPES.get(c) or _control(c) or c for c in value) + '"'


def _control(c: str) -> str | None:
    return f"\\u{ord(c):04X}" if ord(c) < 0x20 or ord(c) == 0x7F else None
