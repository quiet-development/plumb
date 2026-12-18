"""The import-direction step's own rules, run before lint-imports (T2-D36, T2-D39).

Each fixture is a tree that `lint-imports` passes on the composition rules: the silent pass the
rules assume away. `plumb imports` refuses an unread file or an unplaced package (exit 2) and
reports an escaping or dynamic import as a forbidden import (exit 1).
"""

import inspect
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from plumb.cli import main

# make_target, lint are provided by tests/conftest.py

Lint = Callable[[Path, str], subprocess.CompletedProcess[str]]
COMPOSITION = "importlinter.composition.toml"
ENGINE = "src/sandbox/engines/pricing/engine.py"
SHEBANG = "#!/usr/bin/env python\n"
REFUSAL, FINDING = 2, 1


@dataclass(frozen=True)
class Fixture:
    name: str
    edits: dict[str, str]  # path from the repo root -> lines to append (a missing file is created)
    exit: int
    says: tuple[str, ...]  # each must be in the output


FIXTURES = [
    Fixture(
        "unread-file-folder-without-init",
        {"src/sandbox/engines/pricing/helpers/util.py": "X = 1\n"},
        REFUSAL,
        ("unread file", "src/sandbox/engines/pricing/helpers/util.py", "__init__.py"),
    ),
    Fixture(
        # ruff skips INP001 on a file with a `#!` first line, so only the step catches it.
        "unread-file-with-shebang",
        {"src/sandbox/engines/pricing/tools/run.py": SHEBANG + "import os\n"},
        REFUSAL,
        ("unread file", "src/sandbox/engines/pricing/tools/run.py"),
    ),
    Fixture(
        "escaping-import-from-src",
        {"src/helpers.py": "X = 1\n", ENGINE: "import helpers\n"},
        FINDING,
        ("escaping import", "helpers", f"{ENGINE}:"),
    ),
    Fixture(
        "escaping-import-from-root",
        {
            "tests/__init__.py": "",
            "tests/support.py": "X = 1\n",
            ENGINE: "from tests import support\n",
        },
        FINDING,
        ("escaping import", "tests", f"{ENGINE}:"),
    ),
    Fixture(
        "dynamic-import-module",
        {ENGINE: "import importlib\nimportlib.import_module('sandbox.access.orders.access')\n"},
        FINDING,
        ("dynamic import", "importlib.import_module", f"{ENGINE}:"),
    ),
    Fixture(
        "dynamic-import-module-aliased",
        {ENGINE: "from importlib import import_module as load\nload('sandbox.access.orders')\n"},
        FINDING,
        ("dynamic import", "importlib.import_module"),
    ),
    Fixture(
        "dynamic-dunder-import",
        {ENGINE: "__import__('sandbox.access.orders.access')\n"},
        FINDING,
        ("dynamic import", "__import__"),
    ),
    Fixture(
        "dynamic-importlib-util-loader",
        {
            ENGINE: "import importlib.util as u\n"
            "spec = u.spec_from_file_location('m', 'src/sandbox/access/orders/access.py')\n"
            "module = u.module_from_spec(spec)\n"
        },
        FINDING,
        ("dynamic import", "importlib.util.spec_from_file_location"),
    ),
    Fixture(
        # Case 3: two services in a package under a layer that the layout doesn't place.
        "unplaced-package",
        {
            "src/sandbox/engines/group/__init__.py": "",
            "src/sandbox/engines/group/a/__init__.py": "import sandbox.engines.group.b\n",
            "src/sandbox/engines/group/b/__init__.py": "",
        },
        REFUSAL,
        ("unplaced package", "sandbox.engines.group", "service-layout.toml"),
    ),
]


def _apply(root: Path, edits: dict[str, str]) -> None:
    for path, lines in edits.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a", encoding="utf-8") as f:
            f.write(lines)


def _step(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """`plumb imports` as the Action runs it. Before the step existed, argparse exited 2 here."""
    try:
        code = main(["imports", "--root", str(root), "--python-path", "src"])
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
    out = capsys.readouterr()
    return code, out.out + out.err


def test_the_clean_tree_passes(make_target, lint: Lint, capsys) -> None:
    root = make_target()
    code, out = _step(root, capsys)
    assert code == 0, out
    assert "plumb imports:" in out
    assert lint(root, COMPOSITION).returncode == 0


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda f: f.name)
def test_lint_imports_alone_passes_the_fixture(fixture: Fixture, make_target, lint: Lint) -> None:
    """The silent pass: what each rule of the step exists for."""
    root = make_target()
    _apply(root, fixture.edits)
    result = lint(root, COMPOSITION)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda f: f.name)
def test_the_step_refuses_or_finds(fixture: Fixture, make_target, capsys) -> None:
    root = make_target()
    _apply(root, fixture.edits)
    code, out = _step(root, capsys)
    assert code == fixture.exit, out
    for text in fixture.says:
        assert text in out, (text, out)


def test_a_refusal_also_prints_the_findings(make_target, capsys) -> None:
    root = make_target()
    _apply(root, FIXTURES[0].edits)
    _apply(root, {ENGINE: "__import__('os')\n"})
    code, out = _step(root, capsys)
    assert code == REFUSAL
    assert "unread file" in out and "dynamic import" in out


@pytest.mark.parametrize("name", ["json", "alembic"])
def test_a_folder_without_init_is_not_escaping(name: str, make_target, capsys) -> None:
    """A namespace folder loses to any installed package of that name (`alembic init` makes one)."""
    root = make_target()
    _apply(
        root, {f"{name}/env.py": "X = 1\n", ENGINE: f"import {name}\nimport importlib.resources\n"}
    )
    code, out = _step(root, capsys)
    assert code == 0, out


def test_a_relative_import_and_the_root_package_are_not_escaping(make_target, capsys) -> None:
    root = make_target()
    _apply(root, {ENGINE: "from . import contract\nimport sandbox.engines.pricing.contract\n"})
    code, out = _step(root, capsys)
    assert code == 0, out


def test_a_bad_layout_is_a_refusal(make_target, capsys) -> None:
    root = make_target()
    (root / "service-layout.toml").write_text("root_package = 1\n", encoding="utf-8")
    code, _ = _step(root, capsys)
    assert code == REFUSAL


def test_unplaced_comes_from_the_function_the_modules_surface_uses() -> None:
    """T2-D36 (2), T2-D22 (10)'s pattern: both checks call one partition function."""
    from plumb.conformance import surfaces_engine
    from plumb.imports import rules_engine
    from plumb.inputs.contracts import Partition, place_packages

    for module in (surfaces_engine, rules_engine):
        assert "place_packages(" in inspect.getsource(module), module.__name__
    assert [f.name for f in Partition.__dataclass_fields__.values()][3] == "unplaced"
    assert callable(place_packages)


def test_a_path_outside_the_repo_is_a_refusal(make_target, capsys) -> None:
    root = make_target()
    code = main(["imports", "--root", str(root), "--python-path", "../elsewhere"])
    assert code == REFUSAL


def test_a_root_package_plumb_has_loaded_is_a_refusal(make_target, capsys) -> None:
    root = make_target()
    layout = root / "service-layout.toml"
    layout.write_text(layout.read_text().replace('"sandbox', '"pytest'), encoding="utf-8")
    (root / "src" / "sandbox").rename(root / "src" / "pytest")
    code = main(["imports", "--root", str(root), "--python-path", "src"])
    assert code == REFUSAL
    assert "plumb has a module of that name loaded" in capsys.readouterr().err
