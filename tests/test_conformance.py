"""`plumb conformance <document>`: the conformance check, proved on seeded fixtures (DB-D23).

Each test seeds known defects into a copy of the test target and asserts the check reports
exactly those and nothing else: every other finding is a match.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from plumb.cli import main

# make_target is provided by tests/conftest.py

DOC = "docs/design/skeleton.md"
SRC = "src/sandbox"
ORDERING = f"{SRC}/managers/ordering/contract.py"
NO_ROWS = "no Contracts rows in this design document"
PRICE_ROW = (
    "| PricingEngine | PricingEngine | price an order | PricingFacts | PricingPlan | Facts→Plan |\n"
)
CONSOLE = ("operations", "Console", "a Client has no contract module")

Target = Callable[..., Path]


def _edit(root: Path, rel: str, old: str, new: str) -> None:
    path = root / rel
    text = path.read_text()
    assert text.count(old) == 1, f"{rel}: {old!r} occurs {text.count(old)} times"
    path.write_text(text.replace(old, new))


def _check(root: Path) -> tuple[int, dict]:
    out = root / "conformance.json"
    code = main(["conformance", DOC, "--root", str(root), "--json", str(out)])
    return code, json.loads(out.read_text()) if code != 2 else {}


def _not_matches(record: dict) -> set[tuple[str, str, str | None, str]]:
    return {
        (name, f["finding"], f["service"], f["subject"])
        for name, surface in record["surfaces"].items()
        for f in surface["findings"]
        if f["finding"] != "match"
    }


def _not_checked(record: dict) -> set[tuple[str, str, str]]:
    return {
        (name, n["service"], n["reason"])
        for name, surface in record["surfaces"].items()
        for n in surface["not_checked"]
    }


def _matches(record: dict, surface: str) -> set[str]:
    return {
        f["subject"] for f in record["surfaces"][surface]["findings"] if f["finding"] == "match"
    }


def test_clean_target_conforms(make_target: Target) -> None:
    code, record = _check(make_target())
    assert code == 0
    assert _not_matches(record) == set()
    assert _not_checked(record) == {CONSOLE}
    assert len(_matches(record, "operations")) == 4


def test_seeded_defects_are_reported_exactly(make_target: Target) -> None:
    """DB-D23 and T2-D20: four findings and two Not checked records, nothing else."""
    root = make_target()
    # A surplus edge: PricingEngine imports Clock, which its Calls doesn't name.
    _edit(
        root,
        f"{SRC}/engines/pricing/engine.py",
        "from sandbox.engines.pricing.contract",
        "from sandbox.utilities.clock.contract import Clock  # noqa: F401\n"
        "from sandbox.engines.pricing.contract",
    )
    # A shortfall edge: OrderingManager calls OrderAccess but no longer imports it.
    manager = f"{SRC}/managers/ordering/manager.py"
    _edit(root, manager, "from sandbox.access.orders.contract import OrderAccess\n", "")
    _edit(root, manager, "orders: OrderAccess,", "orders: object,")
    # An undeclared operation and an unbound Protocol in OrderingManager's contract module.
    _edit(
        root,
        ORDERING,
        "class Ordering(Protocol):\n",
        "class Auditing(Protocol):\n"
        "    def audit_an_order(self, command: PlaceOrderCommand) -> None: ...\n\n\n"
        "class Ordering(Protocol):\n"
        "    def cancel_an_order(self, command: PlaceOrderCommand) -> None: ...\n",
    )
    # A missing module: a declared service whose package doesn't exist.
    _edit(
        root,
        DOC,
        "| Console | Client |",
        "| ShippingAccess | ResourceAccess | how shipments are stored | I12 | none |\n"
        "| Console | Client |",
    )
    _edit(
        root,
        DOC,
        "\n\n## Rules",
        "\n| I12 | ShippingAccess: record shipments | | ResourceAccess | ShippingAccess "
        "| I11 | 12 | scratch:x.md | r1 |\n\n## Rules",
    )
    (root / "service-layout.toml").write_text(
        (root / "service-layout.toml").read_text()
        + '\n[services.ShippingAccess]\nlayer = "ResourceAccess"\n'
        'package = "sandbox.access.shipping"\ncontract = "sandbox.access.shipping.contract"\n'
    )
    # A service with its Contracts rows removed.
    _edit(root, DOC, "| Clock | Clock | tell the time | | datetime | |\n", "")

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {
        ("call_edges", "surplus", "PricingEngine", "Clock"),
        ("call_edges", "shortfall", "OrderingManager", "OrderAccess"),
        ("operations", "surplus", "OrderingManager", "Ordering.cancel_an_order"),
        ("modules", "shortfall", "ShippingAccess", "sandbox.access.shipping"),
        ("operations", "surplus", "OrderingManager", "Auditing.audit_an_order"),
    }
    assert _not_checked(record) == {
        CONSOLE,
        ("operations", "Clock", NO_ROWS),
        ("operations", "ShippingAccess", NO_ROWS),
        ("call_edges", "ShippingAccess", "package sandbox.access.shipping not found"),
    }


def test_a_service_with_two_contracts(make_target: Target) -> None:
    root = make_target()
    _edit(
        root,
        f"{SRC}/engines/pricing/contract.py",
        "class PricingEngine(Protocol):",
        "class Quoting(Protocol):\n"
        "    def quote_an_order(self, facts: PricingFacts) -> PricingPlan: ...\n\n\n"
        "class PricingEngine(Protocol):",
    )
    _edit(
        root,
        DOC,
        PRICE_ROW,
        PRICE_ROW + PRICE_ROW.replace("PricingEngine | price", "Quoting | quote"),
    )
    _edit(
        root,
        "service-layout.toml",
        'PricingEngine = "PricingEngine"',
        'PricingEngine = "PricingEngine"\nQuoting = "Quoting"',
    )

    code, record = _check(root)

    assert code == 0
    assert {"PricingEngine: price an order", "Quoting: quote an order"} <= _matches(
        record, "operations"
    )


def test_a_class_rename_changes_only_the_layout(make_target: Target) -> None:
    root = make_target()
    before = hashlib.sha256((root / DOC).read_bytes()).hexdigest()
    _edit(root, ORDERING, "class Ordering(Protocol):", "class OrderPlacing(Protocol):")
    console = f"{SRC}/clients/console/app.py"
    _edit(
        root,
        console,
        "import Ordering, PlaceOrderCommand",
        "import OrderPlacing, PlaceOrderCommand",
    )
    _edit(root, console, "ordering: Ordering)", "ordering: OrderPlacing)")
    _edit(
        root,
        "service-layout.toml",
        'OrderingManager = "Ordering"',
        'OrderingManager = "OrderPlacing"',
    )

    code, record = _check(root)

    assert code == 0
    assert hashlib.sha256((root / DOC).read_bytes()).hexdigest() == before
    placed = next(
        f for f in record["surfaces"]["operations"]["findings"]
        if f["subject"] == "OrderingManager: place an order"
    )  # fmt: skip
    assert placed["detail"] == "OrderPlacing.place_an_order"


def test_a_renamed_method_is_a_shortfall_and_a_surplus(make_target: Target) -> None:
    root = make_target()
    _edit(root, ORDERING, "def place_an_order(", "def submit_order(")

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {
        ("operations", "shortfall", "OrderingManager", "OrderingManager: place an order"),
        ("operations", "surplus", "OrderingManager", "Ordering.submit_order"),
    }


def test_a_changed_type_is_a_shortfall_and_a_surplus(make_target: Target) -> None:
    root = make_target()
    _edit(root, ORDERING, "-> PlaceOrderResult: ...", "-> None: ...")

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {
        ("operations", "shortfall", "OrderingManager", "OrderingManager: place an order"),
        ("operations", "surplus", "OrderingManager", "Ordering.place_an_order"),
    }


def test_blank_input_and_output_match_no_parameter_and_none(make_target: Target) -> None:
    root = make_target()
    _edit(
        root,
        f"{SRC}/utilities/clock/contract.py",
        "class Clock(Protocol):\n",
        "class Clock(Protocol):\n    def tick(self) -> None: ...\n\n",
    )
    _edit(
        root,
        DOC,
        "| Clock | Clock | tell the time | | datetime | |\n",
        "| Clock | Clock | tell the time | | datetime | |\n| Clock | Clock | tick | | | |\n",
    )

    code, record = _check(root)

    assert code == 0
    assert "Clock: tick" in _matches(record, "operations")


def test_a_method_no_operation_name_maps_to_is_a_surplus(make_target: Target) -> None:
    root = make_target()
    _edit(
        root,
        ORDERING,
        "class Ordering(Protocol):\n",
        "class Ordering(Protocol):\n    def placeOrder(self) -> None: ...\n",
    )

    code, record = _check(root)

    assert code == 1
    surplus = next(
        f for f in record["surfaces"]["operations"]["findings"] if f["finding"] == "surplus"
    )
    assert surplus["subject"] == "Ordering.placeOrder"
    assert surplus["detail"] == "no conforming operation name maps to this method"


def test_an_undeclared_service_package_is_a_surplus(make_target: Target) -> None:
    root = make_target()
    (root / SRC / "engines" / "tax").mkdir()
    (root / SRC / "engines" / "tax" / "__init__.py").write_text("")

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {("modules", "surplus", None, "sandbox.engines.tax")}


def test_an_unbound_declared_contract_is_an_input_error(make_target: Target) -> None:
    root = make_target()
    _edit(root, "service-layout.toml", 'PricingEngine = "PricingEngine"\n', "")
    assert _check(root)[0] == 2


def test_a_bound_class_that_is_not_a_protocol_is_an_input_error(make_target: Target) -> None:
    root = make_target()
    _edit(root, ORDERING, "class Ordering(Protocol):", "class Ordering:")
    assert _check(root)[0] == 2


def test_a_revising_document_is_an_input_error(make_target: Target) -> None:
    root = make_target()
    _edit(root, DOC, "status: cleared", "status: revising")
    assert _check(root)[0] == 2


def test_markdown_is_rendered_from_the_record(make_target: Target, capsys) -> None:
    root = make_target()
    _edit(root, ORDERING, "def place_an_order(", "def submit_order(")
    _check(root)
    out = capsys.readouterr().out
    assert "| shortfall | OrderingManager | `OrderingManager: place an order` |" in out
    assert "- Console: a Client has no contract module" in out
