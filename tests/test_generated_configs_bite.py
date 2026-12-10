"""The generated configs keep a clean tree and break on every bad-import fixture.

The fixtures are the sandbox's (T2c-1, DB-D23): seven edge kinds and two unlisted importers.
"""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from plumb.cli import main

# make_target, lint are provided by tests/conftest.py

COMPOSITION = "importlinter.composition.toml"
EDGES = "importlinter.edges.toml"
NEW_PACKAGE = ""

Lint = Callable[[Path, str], subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class Fixture:
    name: str
    edits: dict[str, str]  # path under src/ -> lines to append (a missing file is created)
    breaks: list[tuple[str, str]] = field(default_factory=list)  # (config, rule name)


FIXTURES = [
    Fixture(
        "call-up",
        {"sandbox/engines/pricing/engine.py": "import sandbox.managers.ordering.contract\n"},
        [(COMPOSITION, "No calls up")],
    ),
    Fixture(
        "client-calls-non-manager",
        {"sandbox/clients/console/app.py": "import sandbox.engines.pricing.contract\n"},
        [(COMPOSITION, "Clients call Managers and Utilities only")],
    ),
    Fixture(
        "manager-calls-manager",
        {
            "sandbox/managers/billing/__init__.py": NEW_PACKAGE,
            "sandbox/managers/billing/manager.py": "import sandbox.managers.ordering.contract\n",
        },
        [(COMPOSITION, "No Manager -> Manager")],
    ),
    Fixture(
        "engine-calls-engine",
        {
            "sandbox/engines/tax/__init__.py": NEW_PACKAGE,
            "sandbox/engines/tax/engine.py": "import sandbox.engines.pricing.contract\n",
        },
        [(COMPOSITION, "No Engine -> Engine")],
    ),
    Fixture(
        "access-calls-access",
        {
            "sandbox/access/customers/__init__.py": NEW_PACKAGE,
            "sandbox/access/customers/access.py": "import sandbox.access.orders.contract\n",
        },
        [(COMPOSITION, "No ResourceAccess -> ResourceAccess")],
    ),
    Fixture(
        "undeclared-edge",
        {"sandbox/engines/pricing/engine.py": "import sandbox.access.orders.contract\n"},
        [(EDGES, "OrderAccess contract: declared callers only")],
    ),
    Fixture(
        "implementation-import",
        {"sandbox/managers/ordering/manager.py": "import sandbox.engines.pricing.engine\n"},
        [(EDGES, "PricingEngine implementation: composition root only")],
    ),
    Fixture(
        "unlisted-package",
        {
            "sandbox/reports/__init__.py": NEW_PACKAGE,
            "sandbox/reports/summary.py": "import sandbox.access.orders.contract\n",
        },
        [(EDGES, "OrderAccess contract: declared callers only"), (COMPOSITION, "No calls up")],
    ),
    Fixture(
        "unlisted-module",
        {"sandbox/helpers.py": "import sandbox.managers.ordering.contract\n"},
        [
            (EDGES, "OrderingManager contract: declared callers only"),
            (COMPOSITION, "No calls up"),
        ],
    ),
]


@pytest.mark.parametrize("config", [COMPOSITION, EDGES])
def test_clean_tree_keeps_every_rule(
    make_target: Callable[..., Path], lint: Lint, config: str
) -> None:
    root = make_target()
    assert main(["config", "--root", str(root)]) == 0
    result = lint(root, config)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda f: f.name)
def test_fixture_breaks_its_rules(
    make_target: Callable[..., Path], lint: Lint, fixture: Fixture
) -> None:
    root = make_target()
    assert main(["config", "--root", str(root)]) == 0
    for rel, text in fixture.edits.items():
        path = root / "src" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(text)
    for config, rule in fixture.breaks:
        result = lint(root, config)
        assert result.returncode != 0, f"{fixture.name} passed {config}"
        broken = [line for line in result.stdout.splitlines() if " BROKEN" in line]
        assert any(line.startswith(rule) for line in broken), (
            f"{fixture.name}: expected '{rule}' broken under {config}\n{result.stdout}"
        )


def test_new_implementation_module_needs_no_regeneration(
    make_target: Callable[..., Path], lint: Lint
) -> None:
    root = make_target()
    assert main(["config", "--root", str(root)]) == 0
    extra = root / "src" / "sandbox" / "engines" / "pricing" / "rounding.py"
    extra.write_text("import sandbox.utilities.clock.contract\n")
    assert main(["config", "--check", "--root", str(root)]) == 0
    assert lint(root, EDGES).returncode != 0  # PricingEngine declares no call to Clock
