"""The import-direction step's own rules, run before lint-imports (T2-D36, T2-D39).

Each fixture is a tree that `lint-imports` passes on the composition rules: the silent pass the
rules assume away. `plumb imports` refuses an unread file or an unplaced module (exit 2) and
reports an escaping or dynamic import as a forbidden import (exit 1).
"""

import inspect
import os
import re
import shutil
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
MANAGER = "src/sandbox/managers/ordering/loader.py"  # a new file in a Manager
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
    # The eighth review of 066a8c2, F5 (T2-D55): loaders and runpy load a file by path.
    Fixture(
        "dynamic-source-file-loader",
        {
            MANAGER: "import importlib.machinery\n"
            f'importlib.machinery.SourceFileLoader("x", "{ENGINE}").load_module()\n'
        },
        FINDING,
        ("dynamic import", "importlib.machinery.SourceFileLoader", f"{MANAGER}:2"),
    ),
    Fixture(
        "dynamic-source-file-loader-aliased",
        {
            MANAGER: "from importlib.machinery import SourceFileLoader\n"
            f'SourceFileLoader("x", "{ENGINE}").load_module()\n'
        },
        FINDING,
        ("dynamic import", "importlib.machinery.SourceFileLoader", f"{MANAGER}:2"),
    ),
    Fixture(
        "dynamic-sourceless-file-loader",
        {
            MANAGER: "import importlib.machinery as m\n"
            'm.SourcelessFileLoader("x", "engine.pyc").load_module()\n'
        },
        FINDING,
        ("dynamic import", "importlib.machinery.SourcelessFileLoader", f"{MANAGER}:2"),
    ),
    Fixture(
        "dynamic-extension-file-loader",
        {
            MANAGER: "from importlib import machinery\n"
            'machinery.ExtensionFileLoader("x", "engine.so").load_module()\n'
        },
        FINDING,
        ("dynamic import", "importlib.machinery.ExtensionFileLoader", f"{MANAGER}:2"),
    ),
    Fixture(
        "dynamic-runpy-run-module",
        {MANAGER: 'import runpy\nrunpy.run_module("sandbox.engines.pricing.engine")\n'},
        FINDING,
        ("dynamic import", "runpy.run_module", f"{MANAGER}:2"),
    ),
    Fixture(
        "dynamic-runpy-run-path",
        {MANAGER: f'from runpy import run_path\nrun_path("{ENGINE}")\n'},
        FINDING,
        ("dynamic import", "runpy.run_path", f"{MANAGER}:2"),
    ),
    # Review 1 of plumb #8, P3 (T2-D57): pkgutil.resolve_name imports by name; zipimporter loads
    # a module from an archive by path.
    Fixture(
        "dynamic-pkgutil-resolve-name",
        {MANAGER: 'import pkgutil\npkgutil.resolve_name("sandbox.engines.pricing.engine")\n'},
        FINDING,
        ("dynamic import", "pkgutil.resolve_name", f"{MANAGER}:2"),
    ),
    Fixture(
        "dynamic-pkgutil-resolve-name-aliased",
        {MANAGER: 'from pkgutil import resolve_name\nresolve_name("sandbox.engines.pricing")\n'},
        FINDING,
        ("dynamic import", "pkgutil.resolve_name", f"{MANAGER}:2"),
    ),
    Fixture(
        "dynamic-zipimporter",
        {MANAGER: 'import zipimport\nzipimport.zipimporter("x.zip")\n'},
        FINDING,
        ("dynamic import", "zipimport.zipimporter", f"{MANAGER}:2"),
    ),
    Fixture(
        "dynamic-zipimporter-aliased",
        {MANAGER: 'from zipimport import zipimporter\nzipimporter("x.zip")\n'},
        FINDING,
        ("dynamic import", "zipimport.zipimporter", f"{MANAGER}:2"),
    ),
    Fixture(
        # Case 3: two services in a package under a layer that the layout doesn't place.
        "unplaced-module",
        {
            "src/sandbox/engines/group/__init__.py": "",
            "src/sandbox/engines/group/a/__init__.py": "import sandbox.engines.group.b\n",
            "src/sandbox/engines/group/b/__init__.py": "",
        },
        REFUSAL,
        ("unplaced module", "sandbox.engines.group", "service-layout.toml"),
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


def test_importlib_reload_is_not_a_dynamic_import(make_target, capsys) -> None:
    """T2-D55 ruled `importlib.reload` out: it reloads a module already imported by a statement,
    which lint-imports reads (review 1 of plumb #8, P3, T2-D57)."""
    root = make_target()
    _apply(root, {MANAGER: "import importlib\nimport json\nimportlib.reload(json)\n"})
    code, out = _step(root, capsys)
    assert code == 0, out
    assert "importlib.reload" not in out, out


def test_a_refusal_also_prints_the_findings(make_target, capsys) -> None:
    root = make_target()
    _apply(root, FIXTURES[0].edits)
    _apply(root, {ENGINE: "__import__('os')\n"})
    code, out = _step(root, capsys)
    assert code == REFUSAL
    assert "unread file" in out and "dynamic import" in out


@pytest.mark.parametrize("name", ["json", "alembic"])
def test_a_folder_without_init_is_not_escaping(name: str, make_target, capsys) -> None:
    """A name that ends at a folder with no `__init__.py` names no file (T2-D43)."""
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
    """T2-D36 (2), T2-D22 (10)'s pattern: both checks call one partition function, and (Juval,
    2026-12-21) one refusal rule over one reading step."""
    from plumb.conformance import manager as conformance_manager
    from plumb.conformance import surfaces_engine
    from plumb.imports import manager as imports_manager
    from plumb.imports import rules_engine
    from plumb.inputs import contracts
    from plumb.inputs.contracts import Partition, place_packages

    for module in (surfaces_engine, contracts):
        assert "place_packages(" in inspect.getsource(module), module.__name__
    for module in (rules_engine, conformance_manager):
        assert "refusals(" in inspect.getsource(module), module.__name__
    for module in (imports_manager, conformance_manager):
        assert "SourceAccess(" in inspect.getsource(module), module.__name__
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


# T2-D43: an escaping import is defined by the file its name names, read folder by folder from
# the python-path folder or the repo root, with or without `__init__.py`. Juval's table
# (2026-12-18), plus a stdlib name. Each tree is placed at the repo root and in `python-path`.
PLACEMENTS = {"root": "", "python-path": "src/"}
REMEDY = (
    "If `{name}` is meant to name an installed package, rename the repository folder "
    "`{folder}/`; otherwise the import is the defect. Adding `__init__.py` does not fix this."
)


@dataclass(frozen=True)
class Named:
    name: str
    edits: Callable[[str], dict[str, str]]  # the placement's prefix -> edits
    names: str | None  # the file the import names, from the prefix; None: the step passes
    folder: str = ""  # the first folder with no `__init__.py` the walk crossed, from the prefix


NAMED = [
    Named(
        "1-tests-support-no-init",
        lambda p: {f"{p}tests/support.py": "X = 1\n", ENGINE: "from tests import support\n"},
        "tests/support.py",
        "tests",
    ),
    Named(
        "2-alembic-init-folder",
        lambda p: {
            f"{p}alembic/env.py": "X = 1\n",
            f"{p}alembic/versions/0001_first.py": "X = 1\n",
            ENGINE: "from alembic.config import Config\n",
        },
        None,
    ),
    Named(
        "3-nested-folders-no-init",
        lambda p: {
            f"{p}tests/helpers/db.py": "x = 1\n",
            ENGINE: "from tests.helpers.db import x\n",
        },
        "tests/helpers/db.py",
        "tests",
    ),
    Named(
        "4-bare-import-of-a-folder",
        lambda p: {f"{p}alembic/env.py": "X = 1\n", ENGINE: "import alembic\n"},
        None,
    ),
    Named(
        "5-root-alembic-config",
        lambda p: {
            f"{p}alembic/config.py": "class Config: ...\n",
            ENGINE: "from alembic.config import Config\n",
        },
        "alembic/config.py",
        "alembic",
    ),
    Named("6-clean-tree", lambda p: {}, None),
    Named(
        "stdlib-name-logging-handlers",
        lambda p: {f"{p}logging/handlers.py": "X = 1\n", ENGINE: "import logging.handlers\n"},
        "logging/handlers.py",
        "logging",
    ),
]


@pytest.mark.parametrize("placement", PLACEMENTS)
@pytest.mark.parametrize("fixture", NAMED, ids=lambda f: f.name)
def test_an_import_escapes_when_its_name_names_a_file(
    fixture: Named, placement: str, make_target, capsys
) -> None:
    prefix = PLACEMENTS[placement]
    root = make_target()
    _apply(root, fixture.edits(prefix))
    code, out = _step(root, capsys)
    if fixture.names is None:
        assert code == 0, out
        return
    assert code == FINDING, out
    assert f"escaping import: `{ENGINE}:" in out, out
    assert f"names `{prefix}{fixture.names}`, outside `src/sandbox/`" in out, out
    assert REMEDY.format(name=fixture.folder, folder=prefix + fixture.folder) in out, out


@pytest.mark.parametrize("fixture", [f for f in NAMED if f.names], ids=lambda f: f.name)
def test_lint_imports_alone_passes_an_escaping_import(
    fixture: Named, make_target, lint: Lint
) -> None:
    root = make_target()
    _apply(root, fixture.edits(""))
    result = lint(root, COMPOSITION)
    assert result.returncode == 0, result.stdout


def test_fixtures_1_and_5_have_one_message_shape(make_target, capsys) -> None:
    """Eric: plumb can't tell "ambiguous" from "repo-only"; one shape, only the names differ."""
    shape = re.compile(
        r"escaping import: `[^`]+:\d+` `[^`]+` names `[^`]+`, outside `src/sandbox/` "
        r"\(a forbidden import; no exemption allows it\)\. "
        + re.escape(REMEDY).replace(r"\{name\}", "[^`]+").replace(r"\{folder\}", "[^`]+")
    )
    for fixture in (NAMED[0], NAMED[4]):
        root = make_target()
        _apply(root, fixture.edits(""))
        _, out = _step(root, capsys)
        assert shape.search(out), out
        shutil.rmtree(root)


def test_no_escaping_import_message_suggests_adding_init(make_target, capsys) -> None:
    add = re.compile(r"\b(add|put|create)\b[^.]*__init__\.py", re.IGNORECASE)
    for fixture in [f for f in NAMED if f.names] + [FIXTURES[2], FIXTURES[3]]:
        root = make_target()
        _apply(root, fixture.edits("") if isinstance(fixture, Named) else fixture.edits)
        _, out = _step(root, capsys)
        assert "escaping import: " in out, out
        assert not add.search(out), out
        shutil.rmtree(root)


def test_a_regular_package_gets_no_remedy_line(make_target, capsys) -> None:
    root = make_target()
    _apply(root, FIXTURES[3].edits)  # tests/__init__.py exists
    _, out = _step(root, capsys)
    assert "names `tests/support.py`" in out, out
    assert "rename the repository folder" not in out


def test_no_code_path_reads_installed_package_metadata() -> None:
    from plumb.imports import manager, rules_engine
    from plumb.inputs import source_access

    # An import of pkgutil, not the name: DYNAMIC names `pkgutil.resolve_name` as a form to find
    # (review 1 of plumb #8, P3).
    forbidden = (
        "importlib.metadata",
        "find_spec",
        "site-packages",
        "import pkgutil",
        "from pkgutil",
    )
    for module in (manager, rules_engine, source_access):
        text = inspect.getsource(module)
        for name in forbidden:
            assert name not in text, (module.__name__, name)


# The first review of the T2-D43 walk (4e7aa4d): each case below failed on that commit.


def test_a_name_that_reaches_the_package_by_another_name_is_escaping(make_target, capsys) -> None:
    """T2-D43 as restated (2026-12-21): from the repo root the walk crosses `src/` and lands
    inside the target's package. Python loads it a second time as `src.sandbox...`, which
    lint-imports reads as an external package, so a Client could reach an Engine unseen."""
    root = make_target()
    _apply(root, {ENGINE: "from src.sandbox.access.orders import access\n"})
    code, out = _step(root, capsys)
    assert code == FINDING, out
    assert (
        "`src.sandbox.access.orders.access` names `src/sandbox/access/orders/access.py`, inside "
        "`src/sandbox/` by a name lint-imports doesn't read" in out
    ), out
    assert "Import it as `sandbox.access.orders.access`." in out, out
    assert out.count("escaping import:") == 1, out


def test_a_folder_linked_from_outside_the_repo_names_no_file(
    make_target, tmp_path: Path, capsys
) -> None:
    outside = tmp_path / "common" / "shared"
    outside.mkdir(parents=True)
    (outside / "util.py").write_text("X = 1\n")
    root = make_target()
    (root / "shared").symlink_to(outside, target_is_directory=True)
    _apply(root, {ENGINE: "from shared import util\n"})
    code, out = _step(root, capsys)
    assert code == 0, out


def test_a_name_matches_a_folder_only_in_its_own_case(make_target, capsys) -> None:
    """Python's importer checks case; a case-insensitive file system must not change the verdict."""
    root = make_target()
    _apply(root, {"Platform/aws.py": "x = 1\n", ENGINE: "from platform.aws import x\n"})
    code, out = _step(root, capsys)
    assert code == 0, out


def test_a_folder_is_walked_before_a_module_of_the_same_name(make_target, capsys) -> None:
    root = make_target()
    _apply(
        root,
        {
            "tools.py": "X = 1\n",
            "tools/__init__.py": "",
            "tools/db.py": "x = 1\n",
            ENGINE: "from tools.db import x\n",
        },
    )
    code, out = _step(root, capsys)
    assert code == FINDING, out
    assert "names `tools/db.py`" in out, out


def test_a_name_that_reaches_an_init_on_the_way_names_it(make_target, capsys) -> None:
    """T2-D43: a folder's `__init__.py` at any segment; the import loads it."""
    root = make_target()
    _apply(
        root,
        {
            "alembic/__init__.py": "",
            "alembic/versions/0001_first.py": "X = 1\n",
            ENGINE: "import alembic.versions\n",
        },
    )
    code, out = _step(root, capsys)
    assert code == FINDING, out
    assert "names `alembic/__init__.py`" in out, out


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_folder_plumb_cannot_read_names_no_file(make_target, capsys) -> None:
    """It was a refusal (exit 2); T2-D56, C4: an entry the walk can't read names no file."""
    root = make_target()
    _apply(root, {"data/loader.py": "X = 1\n", ENGINE: "from data import loader\n"})
    (root / "data").chmod(0)
    try:
        code, out = _step(root, capsys)
    finally:
        (root / "data").chmod(0o755)
    assert code == 0, out


# The review of 4416ba6.


def test_a_later_name_in_one_statement_is_still_checked(make_target, capsys) -> None:
    root = make_target()
    # `src.missing` names no file; `src.sandbox` would now be escaping itself (T2-D43 as
    # restated 2026-12-21), which would hide whether the later name is read.
    _apply(root, {"src/helpers.py": "X = 1\n", ENGINE: "from src import missing, helpers\n"})
    code, out = _step(root, capsys)
    assert code == FINDING, out
    assert "names `src/helpers.py`" in out, out


def test_the_walk_does_not_follow_a_link_out_of_the_repo(
    make_target, tmp_path: Path, capsys
) -> None:
    outside = tmp_path / "elsewhere" / "ext"
    outside.mkdir(parents=True)
    (outside / "mod.py").write_text("X = 1\n")
    root = make_target()
    _apply(root, {"pkg/__init__.py": "", ENGINE: "import pkg.ext.mod\n"})
    (root / "pkg" / "ext").symlink_to(outside, target_is_directory=True)
    code, out = _step(root, capsys)
    assert code == FINDING, out
    assert "names `pkg/__init__.py`" in out, out


# The review of f97f756: one entry test for every step of the walk.


def test_an_init_linked_out_of_the_repo_is_absent(make_target, tmp_path: Path, capsys) -> None:
    target = tmp_path / "elsewhere.py"
    target.write_text("X = 1\n")
    root = make_target()
    _apply(root, {"helpers/util.py": "X = 1\n", ENGINE: "import helpers\n"})
    (root / "helpers" / "__init__.py").symlink_to(target)
    code, out = _step(root, capsys)
    assert code == 0, out


def test_a_link_loop_names_no_file(make_target, capsys) -> None:
    root = make_target()
    _apply(root, {"pkg/__init__.py": "", ENGINE: "import pkg.loop\n"})
    (root / "pkg" / "loop").symlink_to("loop")
    code, out = _step(root, capsys)
    assert code == FINDING, out
    assert "names `pkg/__init__.py`" in out, out


def test_a_file_plumb_can_t_read_is_a_refusal(make_target, capsys) -> None:
    """A broken link listed as `*.py`: exit 2 with the path, not a traceback (exit 1)."""
    root = make_target()
    (root / "src/sandbox/engines/pricing/old.py").symlink_to(root / "nowhere.py")
    code = main(["imports", "--root", str(root), "--python-path", "src"])
    assert code == REFUSAL
    assert "src/sandbox/engines/pricing/old.py: can't read it" in capsys.readouterr().err


def test_a_python_path_of_more_than_one_folder_is_a_refusal(make_target, capsys) -> None:
    """Until v0.5.0 the input was lint-imports' PYTHONPATH; now it is one folder."""
    root = make_target()
    code = main(["check", "composition-rules", "--root", str(root), "--python-path", "src:gen"])
    assert code == REFUSAL
    assert "python-path 'src:gen': one folder" in capsys.readouterr().err


def test_a_relative_import_above_the_top_level_package_names_nothing(make_target, capsys) -> None:
    """Python refuses it at import time, so it names no file and is not escaping."""
    root = make_target()
    (root / "src/helpers.py").write_text("X = 1\n")
    _apply(root, {ENGINE: "from .... import helpers\n"})
    code, out = _step(root, capsys)
    assert code == 0, out


def test_a_file_plumb_s_python_can_t_parse_names_that_python(make_target, capsys) -> None:
    """The third review of plumb #7: newer syntax on an older runner is refused; the message
    says which Python plumb ran on and how to run it on the target's (Juval, 2026-12-21)."""
    import sys

    root = make_target()
    _apply(root, {ENGINE: "def broken(:\n"})
    code = main(["imports", "--root", str(root), "--python-path", "src"])
    assert code == REFUSAL
    err = capsys.readouterr().err
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    assert f"can't parse it with Python {python}, the Python plumb runs on" in err, err
    assert "uvx --python <version>" in err, err


# The seventh review of plumb #7 (T2-plumb-rq-r7).


def test_a_package_folder_plumb_cannot_list_is_a_refusal(make_target, capsys) -> None:
    """grimp skips a folder it can't list, and so did the package's own listing: a forbidden
    import in it passed both rules (exit 0). The listing now refuses, as the walk does."""
    root = make_target()
    impl = "src/sandbox/engines/pricing/impl"
    _apply(root, {f"{impl}/__init__.py": "", f"{impl}/x.py": "import importlib\n"})
    (root / impl).chmod(0)
    try:
        code, out = _step(root, capsys)
    finally:
        (root / impl).chmod(0o755)
    assert code == REFUSAL, out
    assert "impl" in out and "can't read" in out, out


# T2-D51 (T2-plumb-rq-r7b): plumb's own rules read what grimp reads. A module in the graph
# under the root package with no file in plumb's listing is an unlisted module (Eric).

IMPL = "src/sandbox/engines/pricing/impl"
DYNAMIC_X = 'import importlib\n\nimportlib.import_module("os")\n'


def _composition(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(["check", "composition-rules", "--root", str(root), "--python-path", "src"])
    out = capsys.readouterr()
    return code, out.out + out.err


def test_a_graph_module_with_no_file_is_an_unlisted_module(make_target) -> None:
    """Juval's test: no link in the input, so only the two-way check passes it."""
    from plumb.inputs.contracts import Source, refusals
    from plumb.inputs.service_layout_access import ServiceLayoutAccess
    from plumb.inputs.source_access import SourceAccess

    root = make_target()
    layout = ServiceLayoutAccess(root).read()
    read = SourceAccess(root, "src", remedy="").read("sandbox", parse=False)
    ghost = "sandbox.engines.pricing.ghost"
    refused = refusals(layout, Source(read.package_dir, read.files, read.graph_modules | {ghost}))
    assert refused
    assert refused.unlisted_modules == (ghost,)
    assert [line for line in refused.lines() if line.startswith(f"unlisted module {ghost}: ")]


def test_a_folder_linked_from_outside_src_is_an_unlisted_module(make_target, capsys) -> None:
    """The probe: grimp follows the link, plumb's listing does not, so a dynamic import there
    passed composition-rules (exit 0)."""
    root = make_target()
    _apply(root, {"shared_impl/__init__.py": "", "shared_impl/x.py": DYNAMIC_X})
    (root / IMPL).symlink_to("../../../../shared_impl", target_is_directory=True)
    code, out = _composition(root, capsys)
    assert code == REFUSAL, out
    assert "unlisted module sandbox.engines.pricing.impl.x: " in out, out


def test_a_folder_linked_inside_src_is_an_unlisted_module(make_target, capsys) -> None:
    """A link to a sibling folder under the package: the refusal must not rest on the
    target being outside the repo or the python path."""
    root = make_target()
    shared = "src/sandbox/engines/pricing/shared"
    _apply(root, {f"{shared}/__init__.py": "", f"{shared}/x.py": "X = 1\n"})
    (root / IMPL).symlink_to("shared", target_is_directory=True)
    code, out = _composition(root, capsys)
    assert code == REFUSAL, out
    assert "unlisted module sandbox.engines.pricing.impl.x: " in out, out
    assert "unlisted module sandbox.engines.pricing.shared" not in out, out


def test_the_same_file_in_a_real_folder_is_still_a_finding(make_target, capsys) -> None:
    root = make_target()
    _apply(root, {f"{IMPL}/__init__.py": "", f"{IMPL}/x.py": DYNAMIC_X})
    code, out = _composition(root, capsys)
    assert code == FINDING, out
    assert "dynamic import (importlib.import_module)" in out, out
    assert "unlisted module" not in out, out


def test_a_manager_loading_an_engine_by_path_fails_composition_rules(make_target, capsys) -> None:
    """The eighth review's F5 probe: it passed composition-rules (exit 0)."""
    root = make_target()
    _apply(
        root,
        {
            MANAGER: "import importlib.machinery\n"
            f'importlib.machinery.SourceFileLoader("x", "{ENGINE}").load_module()\n'
        },
    )
    code, out = _composition(root, capsys)
    assert code == FINDING, out
    assert "dynamic import (importlib.machinery.SourceFileLoader)" in out, out


# The eighth review of 066a8c2, F1 (T2-D55): an unread file whose path below the package folder
# has a segment no import can name is told to rename it, not to add an __init__.py.

ENGINES = "src/sandbox/engines"
NOT_IDENTIFIER = {
    f"{ENGINES}/.ipynb_checkpoints/pricing-checkpoint.py": ".ipynb_checkpoints",
    f"{ENGINES}/.hidden/__init__.py": ".hidden",
    f"{ENGINES}/.hidden/mod.py": ".hidden",
    f"{ENGINES}/pricing/.scratch.py": ".scratch",
    f"{ENGINES}/v1.2/m.py": "v1.2",
    f"{ENGINES}/pricing/some.module.py": "some.module",
}
NO_INIT = f"{ENGINES}/pricing/helpers/util.py"


def test_an_unread_file_names_a_segment_no_import_can_name(make_target, capsys) -> None:
    from plumb.inputs.contracts import refusals
    from plumb.inputs.service_layout_access import ServiceLayoutAccess
    from plumb.inputs.source_access import SourceAccess

    root = make_target()
    _apply(root, {path: "X = 1\n" for path in [*NOT_IDENTIFIER, NO_INIT]})
    layout = ServiceLayoutAccess(root).read()
    read = SourceAccess(root, "src", remedy="").read("sandbox", parse=False)
    lines = refusals(layout, read).lines()
    for path, segment in NOT_IDENTIFIER.items():
        said = [line for line in lines if line.startswith(f"unread file {path}: ")]
        assert said == [
            f"unread file {path}: not a module in the import graph, so no rule reads it. "
            + f'"{segment}" is not a Python identifier, so no import can name it: rename it, or '
            + "move it out of the root package"
        ], (path, lines)
    said = [line for line in lines if line.startswith(f"unread file {NO_INIT}: ")]
    assert said == [
        f"unread file {NO_INIT}: not a module in the import graph, so no rule reads it. "
        + "Put an __init__.py in every folder under the root package"
    ], lines
    code, out = _composition(root, capsys)
    assert code == REFUSAL, out


# Review 1 of plumb #8, P7 and P10 (T2-D57): a keyword is an identifier no import can name, and
# a file named `.py` has an empty stem; each got the advice to add an __init__.py.

UNREAD = "not a module in the import graph, so no rule reads it. "
UNNAMEABLE = "so no import can name it: rename it, or move it out of the root package"


def test_an_unread_file_gives_a_reason_true_of_its_segment(make_target, capsys) -> None:
    from plumb.inputs.contracts import refusals
    from plumb.inputs.service_layout_access import ServiceLayoutAccess
    from plumb.inputs.source_access import SourceAccess

    keyword, plain, empty = (
        f"{ENGINES}/class/m.py",
        f"{ENGINES}/klass/m.py",
        f"{ENGINES}/pricing/.py",
    )
    root = make_target()
    _apply(root, {path: "X = 1\n" for path in (keyword, plain, empty)})
    layout = ServiceLayoutAccess(root).read()
    read = SourceAccess(root, "src", remedy="").read("sandbox", parse=False)
    lines = refusals(layout, read).lines()
    assert f'unread file {keyword}: {UNREAD}"class" is a Python keyword, {UNNAMEABLE}' in lines
    assert (
        f"unread file {plain}: {UNREAD}Put an __init__.py in every folder under the root package"
        in lines
    )
    assert f'unread file {empty}: {UNREAD}".py" is not a Python identifier, {UNNAMEABLE}' in lines
    code, out = _composition(root, capsys)
    assert code == REFUSAL, out


def test_a_hyphen_in_a_file_name_in_a_package_is_not_refused(make_target, capsys) -> None:
    """The verdict is unchanged: grimp reads `price-rules.py`, so it is no unread file."""
    root = make_target()
    _apply(root, {f"{ENGINES}/pricing/price-rules.py": "X = 1\n"})
    code, out = _composition(root, capsys)
    assert code == 0, out


# The eighth review of 066a8c2, F6 (T2-D55): a listed file is shown by its listed path, and one
# that links out of the repository is a refusal.

COMPAT = "src/sandbox/engines/pricing/compat.py"
VENDORED = 'import importlib\nimportlib.import_module("x")\n'


def test_a_linked_file_is_named_by_its_listed_path(make_target, capsys) -> None:
    """It said `vendor/compat.py:2`, the link's target, while its module came from the link."""
    root = make_target()
    _apply(root, {"vendor/compat.py": VENDORED})
    (root / COMPAT).symlink_to("../../../../vendor/compat.py")
    code, out = _composition(root, capsys)
    assert code == FINDING, out
    assert f"{COMPAT}:2" in out, out
    assert "vendor/compat.py" not in out, out


def test_a_file_linked_from_outside_the_repo_is_a_refusal(make_target, tmp_path, capsys) -> None:
    """It said "<abs> resolves outside the repo root <abs>"."""
    root = make_target()
    outside = tmp_path / "outside.py"
    outside.write_text(VENDORED, encoding="utf-8")
    (root / COMPAT).symlink_to(outside)
    code, out = _composition(root, capsys)
    assert code == REFUSAL, out
    assert (
        f"{COMPAT}: links outside the repository, and plumb reads only the repository tree: "
        "make it a real file"
    ) in out, out
    assert str(tmp_path) not in out, out


# The combined review of v0.4.0..90b9687 (T2-D56).


@pytest.mark.parametrize("statement", ["from tools import helper\n", "import tools.helper\n"])
def test_an_escaping_import_is_labelled_by_the_name_that_names_the_file(
    make_target, statement: str, capsys
) -> None:
    """C5: `from tools import helper` said `tools` names `tools/helper.py`; `tools` names none."""
    root = make_target()
    _apply(root, {"tools/helper.py": "X = 1\n", ENGINE: statement})
    code, out = _step(root, capsys)
    assert code == FINDING, out
    assert "`tools.helper` names `tools/helper.py`" in out, out


@pytest.mark.parametrize(
    ("files", "statement", "says"),
    [
        (
            {"tools.py": "def helper(): ...\n"},
            "from tools import helper\n",
            "`tools` names `tools.py`",
        ),
        (
            {"tools/helper.py": "X = 1\n"},
            "from tools import helper\n",
            "`tools.helper` names `tools/helper.py`",
        ),
        (
            {"tools/__init__.py": "", "tools/helper.py": "X = 1\n"},
            "from tools import helper\n",
            "`tools.helper` names `tools/helper.py`",
        ),
        ({"tools.py": "X = 1\n"}, "import tools\n", "`tools` names `tools.py`"),
    ],
)
def test_an_escaping_import_is_labelled_by_the_shortest_name_that_names_the_file(
    make_target, files: dict[str, str], statement: str, says: str, capsys
) -> None:
    """Review 1 of plumb #8, P5 (T2-D57): after C5, `from tools import helper` with `helper` a
    function in `tools.py` said `tools.helper` names `tools.py`, and no module `tools.helper`
    exists. The `from` base is the label when it names the same file as the member."""
    root = make_target()
    _apply(root, {**files, ENGINE: statement})
    code, out = _step(root, capsys)
    assert code == FINDING, out
    assert says in out, out


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_repo_folder_plumb_cannot_list_names_no_file(make_target, capsys) -> None:
    """C4: a root-owned `json/` at the repo root (a docker volume, a cache) made `import json`
    a refusal locally, though CI, which has no such folder, finds no file."""
    root = make_target()
    _apply(root, {"json/__init__.py": "", ENGINE: "import json\n"})
    (root / "json").chmod(0)
    try:
        code, out = _composition(root, capsys)
    finally:
        (root / "json").chmod(0o755)
    assert code == 0, out
    assert "Contracts: 6 kept, 0 broken." in out, out


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_repo_folder_plumb_can_list_but_not_search_names_no_file(make_target, capsys) -> None:
    """C4: `data/` lists `__init__.py`, but stat on it is refused."""
    root = make_target()
    _apply(root, {"data/__init__.py": "", "data/loader.py": "X = 1\n", ENGINE: "import data\n"})
    (root / "data").chmod(0o444)
    try:
        code, out = _composition(root, capsys)
    finally:
        (root / "data").chmod(0o755)
    assert code == 0, out
    assert "Contracts: 6 kept, 0 broken." in out, out


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_package_folder_plumb_cannot_list_is_still_a_refusal(make_target, capsys) -> None:
    """C4 leaves `_listed`'s refusal (fbb58ec): under the package, coverage is at stake."""
    root = make_target()
    _apply(root, {f"{IMPL}/__init__.py": "", f"{IMPL}/x.py": "X = 1\n"})
    (root / IMPL).chmod(0)
    try:
        code, out = _composition(root, capsys)
    finally:
        (root / IMPL).chmod(0o755)
    assert code == REFUSAL, out
    assert "impl: can't read it" in out, out


def test_the_walk_reads_an_entry_it_can_t_test_as_naming_no_file(make_target, monkeypatch) -> None:
    """C4: `_is` getting an OSError means the entry names no file, as a link loop does."""
    from plumb.inputs import source_access

    root = make_target().resolve()
    _apply(root, {"pkg/__init__.py": "", "pkg/mod.py": "X = 1\n"})
    is_file = Path.is_file

    def refused(path: Path) -> bool:
        if path.name == "mod.py":
            raise PermissionError(13, "Permission denied", str(path))
        return is_file(path)

    monkeypatch.setattr(Path, "is_file", refused)
    found = source_access._walk(root, ["pkg", "mod"], None, root)
    assert found == (root / "pkg" / "__init__.py", None), found


# The combined review of v0.4.0..90b9687, C3 (T2-D56, Juval; noun Eric): two listed files that
# give one module name are an ambiguous module. The graph has one node for the name, so
# lint-imports reads at most one of the files and the others' imports go unchecked.

PRICING = f"{ENGINES}/pricing"
UPWARD = "from sandbox.managers.ordering import manager\n"


def _ambiguous(module: str, *paths: str) -> str:
    named = ", ".join(paths[:-1]) + f" and {paths[-1]}"
    return (
        f"ambiguous module {module}: {named} give this name, and a module name names one file, "
        "so no rule reads the others' imports: rename all but one"
    )


def _rules(rules: str, root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(["check", rules, "--root", str(root), "--python-path", "src"])
    out = capsys.readouterr()
    return code, out.out + out.err


@pytest.mark.parametrize("rules", ["composition-rules", "edge-rules"])
def test_a_dotted_file_beside_its_package_path_is_an_ambiguous_module(
    make_target, capsys, rules: str
) -> None:
    """Probe c3s: the upward import in `foo.bar.py` passed both checks (exit 0)."""
    root = make_target()
    _apply(
        root,
        {
            f"{PRICING}/foo/__init__.py": "",
            f"{PRICING}/foo/bar.py": "x = 1\n",
            f"{PRICING}/foo.bar.py": UPWARD,
        },
    )
    code, out = _rules(rules, root, capsys)
    assert code == REFUSAL, out
    line = _ambiguous(
        "sandbox.engines.pricing.foo.bar", f"{PRICING}/foo.bar.py", f"{PRICING}/foo/bar.py"
    )
    assert line in out, out


def test_a_dynamic_import_in_a_dotted_file_is_an_ambiguous_module(make_target, capsys) -> None:
    """Probe c3: the dynamic import in `foo.bar.py`, beside `foo/bar.py`."""
    root = make_target()
    _apply(
        root,
        {
            f"{PRICING}/foo/__init__.py": "",
            f"{PRICING}/foo/bar.py": "x = 1\n",
            f"{PRICING}/foo.bar.py": VENDORED,
        },
    )
    code, out = _composition(root, capsys)
    assert code == REFUSAL, out
    line = _ambiguous(
        "sandbox.engines.pricing.foo.bar", f"{PRICING}/foo.bar.py", f"{PRICING}/foo/bar.py"
    )
    assert line in out, out


@pytest.mark.parametrize(
    "edits",
    [
        # bq2: the upward import in `foo/__init__.py` passed both checks (exit 0).
        {f"{PRICING}/foo/__init__.py": UPWARD, f"{PRICING}/foo.py": "x = 1\n"},
        # bq1: the upward import in `foo.py` gave exit 1; the tree is refused all the same.
        {f"{PRICING}/foo/__init__.py": "x = 1\n", f"{PRICING}/foo.py": UPWARD},
    ],
    ids=["bq2-import-in-init", "bq1-import-in-module"],
)
@pytest.mark.parametrize("rules", ["composition-rules", "edge-rules"])
def test_a_module_beside_a_package_of_its_name_is_an_ambiguous_module(
    make_target, capsys, rules: str, edits: dict[str, str]
) -> None:
    root = make_target()
    _apply(root, edits)
    code, out = _rules(rules, root, capsys)
    assert code == REFUSAL, out
    line = _ambiguous(
        "sandbox.engines.pricing.foo", f"{PRICING}/foo.py", f"{PRICING}/foo/__init__.py"
    )
    assert line in out, out


def test_a_dotted_file_alone_is_an_unread_file_not_an_ambiguous_module(make_target, capsys) -> None:
    """Probe c3c: no `foo/bar.py`, so one file gives the name; the F1 wording stands."""
    root = make_target()
    _apply(root, {f"{PRICING}/foo.bar.py": UPWARD})
    code, out = _composition(root, capsys)
    assert code == REFUSAL, out
    assert (
        f"unread file {PRICING}/foo.bar.py: not a module in the import graph, so no rule reads "
        'it. "foo.bar" is not a Python identifier, so no import can name it: rename it, or move '
        "it out of the root package"
    ) in out, out
    assert "ambiguous module" not in out, out


def test_refusals_name_every_file_of_an_ambiguous_module(make_target) -> None:
    """Three files, one name: one refusal naming all three, sorted."""
    from plumb.inputs.contracts import AmbiguousModule, Source, SourceFile, refusals
    from plumb.inputs.service_layout_access import ServiceLayoutAccess
    from plumb.inputs.source_access import SourceAccess

    root = make_target()
    layout = ServiceLayoutAccess(root).read()
    read = SourceAccess(root, "src", remedy="").read("sandbox", parse=False)
    module = "sandbox.engines.pricing.foo"
    paths = (f"{PRICING}/foo/__init__.py", f"{PRICING}/foo.py", f"{PRICING}/Foo.py")
    files = read.files + tuple(SourceFile(p, module, None) for p in reversed(paths))
    refused = refusals(layout, Source(read.package_dir, files, read.graph_modules | {module}))
    assert refused
    ordered = tuple(sorted(paths))
    assert refused.ambiguous_modules == (AmbiguousModule(module, ordered),)
    said = [line for line in refused.lines() if line.startswith("ambiguous module ")]
    assert said == [
        (
            f"ambiguous module {module}: {ordered[0]}, {ordered[1]} and {ordered[2]} give this "
            "name, and a module name names one file, so no rule reads the others' imports: "
            "rename all but one"
        )
    ], said
    assert refused.unread_files == () and refused.unlisted_modules == ()


# Review 1 of plumb #8, P6 and P9 (T2-D57): the package folder is shown as listed, as F6 shows
# each listed file, and a folder on the way to it that links out of the repository is refused.


def _linked(root: Path, python_path: str, target: Path | str) -> Path:
    """Moves the package to `target` (from the repo root, or absolute) and links
    `<python_path>/sandbox` to it. Returns the package's new folder."""
    package = target if isinstance(target, Path) else root / target
    package.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(root / "src/sandbox", package)
    (root / python_path).mkdir(exist_ok=True)
    link = root / python_path / "sandbox"
    link.symlink_to(os.path.relpath(package, link.parent), target_is_directory=True)
    return package


def _imports(root: Path, python_path: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(["imports", "--root", str(root), "--python-path", python_path])
    out = capsys.readouterr()
    return code, out.out + out.err


def test_an_unread_file_in_a_linked_package_gets_the_init_remedy(make_target, capsys) -> None:
    """P6: it said `"py-src" is not a Python identifier`: the resolved package folder was
    stripped from a listed path, which stripped nothing."""
    root = make_target()
    package = _linked(root, "py-src", "packages/sandbox")
    _apply(package, {"engines/helpers/util.py": "X = 1\n"})
    code, out = _imports(root, "py-src", capsys)
    assert code == REFUSAL, out
    assert (
        "unread file py-src/sandbox/engines/helpers/util.py: not a module in the import graph, "
        "so no rule reads it. Put an __init__.py in every folder under the root package"
    ) in out, out
    assert "is not a Python identifier" not in out, out


def test_an_escaping_import_in_a_linked_package_names_the_package_as_listed(
    make_target, capsys
) -> None:
    """P6: the site was `py-src/sandbox/...` and the package `inside packages/sandbox/`."""
    root = make_target()
    package = _linked(root, "py-src", "packages/sandbox")
    _apply(root, {"tools.py": "X = 1\n"})
    statements = "import packages.sandbox.access.orders.access\nimport tools\n"
    _apply(package, {"engines/pricing/engine.py": statements})
    code, out = _imports(root, "py-src", capsys)
    assert code == FINDING, out
    assert (
        "`packages.sandbox.access.orders.access` names `py-src/sandbox/access/orders/access.py`, "
        "inside `py-src/sandbox/` by a name lint-imports doesn't read"
    ) in out, out
    assert "Import it as `sandbox.access.orders.access`." in out, out
    assert "`tools` names `tools.py`, outside `py-src/sandbox/`" in out, out
    assert "packages/sandbox" not in out, out


def test_a_package_folder_linked_out_of_the_repo_is_a_refusal(
    make_target, tmp_path, capsys
) -> None:
    """P9: it blamed `src/sandbox/__init__.py`, a real file, and said to make it a real file."""
    root = make_target()
    _linked(root, "src", tmp_path / "outside" / "sandbox")
    code, out = _step(root, capsys)
    assert code == REFUSAL, out
    assert (
        "src/sandbox: links outside the repository, and plumb reads only the repository tree: "
        "make it a real folder"
    ) in out, out
    assert "__init__.py" not in out, out
    assert str(tmp_path / "outside") not in out, out


def test_a_python_path_folder_linked_out_of_the_repo_is_a_refusal(
    make_target, tmp_path, capsys
) -> None:
    root = make_target()
    outside = tmp_path / "outside-src"
    shutil.move(root / "src", outside)
    (root / "src").symlink_to(outside, target_is_directory=True)
    code, out = _step(root, capsys)
    assert code == REFUSAL, out
    assert (
        "src: links outside the repository, and plumb reads only the repository tree: "
        "make it a real folder"
    ) in out, out


def test_a_package_folder_linked_inside_the_repo_passes(make_target, capsys) -> None:
    """P9's control."""
    root = make_target()
    _linked(root, "src", "packages/sandbox")
    code, out = _step(root, capsys)
    assert code == 0, out
