"""The generated configs keep a clean tree and break on every bad-import fixture.

The fixtures are the sandbox's seven edge kinds and two unlisted importers (T2c-1, DB-D23),
plus `client-calls-client` (T2-D23).
"""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from plumb.cli import main
from plumb.config.rules_engine import _layer_independence
from plumb.inputs.service_layout_access import ServiceLayoutAccess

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
        # The layers rule allows imports within a layer; this one doesn't (T2-D23).
        "client-calls-client",
        {
            "sandbox/clients/kiosk/__init__.py": NEW_PACKAGE,
            "sandbox/clients/kiosk/app.py": "import sandbox.clients.console.app\n",
        },
        [(COMPOSITION, "No Client -> Client")],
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


def test_grouped_clients_are_independent(make_target: Callable[..., Path], lint: Lint) -> None:
    # Two layout Clients under a grouping package (T2-D22 (9)): `sandbox.clients.*` treats
    # `web` as one unit, so the grouping package gets its own rule (T2-D23).
    root = make_target()
    layout = root / "service-layout.toml"
    layout.write_text(
        layout.read_text()
        + '\n[services.Admin]\nlayer = "Client"\npackage = "sandbox.clients.web.admin"\n'
        + '\n[services.Public]\nlayer = "Client"\npackage = "sandbox.clients.web.public"\n'
    )
    for package in ("web", "web/admin", "web/public"):
        (root / "src/sandbox/clients" / package).mkdir(exist_ok=True)
        (root / "src/sandbox/clients" / package / "__init__.py").write_text("")
    (root / "src/sandbox/clients/web/public/page.py").write_text("X = 1\n")
    assert main(["config", "--root", str(root)]) == 0
    clean = lint(root, COMPOSITION)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    (root / "src/sandbox/clients/web/admin/view.py").write_text(
        "import sandbox.clients.web.public.page\n"
    )
    result = lint(root, COMPOSITION)
    broken = [line for line in result.stdout.splitlines() if " BROKEN" in line]
    assert [line.split(" BROKEN")[0] for line in broken] == [
        "No Client -> Client (in sandbox.clients.web)"
    ], result.stdout


def _add(root: Path, toml: str) -> None:
    layout = root / "service-layout.toml"
    layout.write_text(layout.read_text() + toml)


def test_an_exemption_under_a_layer_is_not_a_client_client_finding(
    make_target: Callable[..., Path], lint: Lint
) -> None:
    root = make_target()
    _add(root, '\n[exemptions.harness]\npackage = "sandbox.clients.harness"\nreason = "R."\n')
    (root / "src/sandbox/clients/harness").mkdir()
    (root / "src/sandbox/clients/harness/__init__.py").write_text("")
    (root / "src/sandbox/clients/harness/run.py").write_text("import sandbox.clients.console\n")
    assert main(["config", "--root", str(root)]) == 0
    result = lint(root, COMPOSITION)
    assert result.returncode == 0, result.stdout + result.stderr


def test_grouping_twins_nest_and_keep_the_ignores(make_target: Callable[..., Path]) -> None:
    # Two-level grouping (fin, fin.tax); each twin carries the queued-call ignores.
    root = make_target()
    _add(
        root,
        '\n[services.Tax]\nlayer = "Manager"\npackage = "sandbox.managers.fin.tax.vat"\n'
        'contract = "sandbox.managers.fin.tax.vat.contract"\n'
        '\n[services.Ledger]\nlayer = "Manager"\npackage = "sandbox.managers.fin.ledger"\n'
        'contract = "sandbox.managers.fin.ledger.contract"\n',
    )
    layout = ServiceLayoutAccess(root).read()
    queued = ["sandbox.managers.fin.ledger -> sandbox.managers.fin.tax.vat.contract"]
    rules = _layer_independence(layout, "Manager", "no-manager-manager", "M", queued)
    assert [r.split("\n")[1] for r in rules] == [
        'id = "no-manager-manager"',
        'id = "no-manager-manager-fin"',
        'id = "no-manager-manager-fin.tax"',
    ]
    assert all(f'ignore_imports = ["{queued[0]}"]' in r for r in rules)
