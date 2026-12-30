"""`plumb conformance <document>`: the conformance check, proved on seeded fixtures (DB-D23).

Each test seeds known defects into a copy of the test target and asserts the check reports
exactly those and nothing else: every other finding is a match.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from plumb.cli import main

# make_target, make_document are provided by tests/conftest.py

DOC = "docs/design/skeleton.md"
SRC = "src/sandbox"
ORDERING = f"{SRC}/managers/ordering/contract.py"
NO_ROWS = "no Contracts rows in any cleared design document"
PRICE_ROW = (
    "| PricingEngine | PricingEngine | price an order | PricingFacts | PricingPlan | Facts→Plan |\n"
)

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
    assert _not_checked(record) == set()
    assert len(_matches(record, "operations")) == 4


def test_seeded_defects_are_reported_exactly(make_target: Target) -> None:
    """DB-D23 and T2-D20: five findings and three Not checked records, nothing else."""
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
        ("operations", "Clock", NO_ROWS),
        ("operations", "ShippingAccess", NO_ROWS),
        ("call_edges", "ShippingAccess", "package sandbox.access.shipping not built"),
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
    _append(
        root,
        "service-layout.toml",
        '\n[services.TaxEngine]\nlayer = "Engine"\npackage = "sandbox.engines.tax"\n'
        'contract = "sandbox.engines.tax.contract"\n',
    )

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {("modules", "surplus", "TaxEngine", "sandbox.engines.tax")}


def test_an_unplaced_module_is_a_refusal(make_target: Target, capsys) -> None:
    """Juval (2026-12-21): conformance runs `plumb check`'s refusals, from the same function,
    before it classifies anything. At v0.5.0's first cut it was a modules surplus."""
    root = make_target()
    (root / SRC / "engines" / "tax").mkdir()
    (root / SRC / "engines" / "tax" / "__init__.py").write_text("")

    code, _ = _check(root)

    assert code == 2
    err = capsys.readouterr().err
    assert "refusal: the conformance check can't evaluate this tree" in err
    assert "unplaced module sandbox.engines.tax" in err


def test_an_unread_file_is_a_refusal_not_a_service_never_built(make_target: Target, capsys):
    """A service's folder written with no `__init__.py`: grimp skips it, so without the
    refusal conformance would call the service not built, for the wrong reason."""
    root = make_target()
    folder = root / SRC / "access" / "shipping"
    folder.mkdir()
    (folder / "access.py").write_text("X = 1\n")

    code, _ = _check(root)

    assert code == 2
    assert "unread file src/sandbox/access/shipping/access.py" in capsys.readouterr().err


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
    _edit(root, DOC, "| Clock | Clock | tell the time | | datetime | |\n", "")
    _check(root)
    out = capsys.readouterr().out
    assert "| shortfall | OrderingManager | `OrderingManager: place an order` |" in out
    assert f"- Clock: {NO_ROWS}" in out


# T2c-3c: plumb #2 review fixes, with T2-D22's rulings on 8-11.

PRICING = f"{SRC}/engines/pricing/contract.py"
ORDERING_CLASS = (
    "class Ordering(Protocol):\n"
    "    def place_an_order(self, command: PlaceOrderCommand) -> PlaceOrderResult: ...\n"
)
TAX_LAYOUT = (
    '\n[services.TaxEngine]\nlayer = "Engine"\npackage = "sandbox.engines.tax"\n'
    'contract = "sandbox.engines.tax.contract"\n'
)
UNION_ROW = (
    "| OrderingManager | OrderingManager | place an order | PlaceOrderCommand "
    "| PlaceOrderResult \\| None | Command→Result |\n"
)
ORDER_ROW = (
    "| OrderingManager | OrderingManager | place an order | PlaceOrderCommand "
    "| PlaceOrderResult | Command→Result |\n"
)


def _package(root: Path, dotted: str) -> None:
    parts = dotted.split(".")
    for n in range(1, len(parts) + 1):
        path = root / "src" / Path(*parts[:n])
        path.mkdir(exist_ok=True)
        (path / "__init__.py").touch()


def _append(root: Path, rel: str, text: str) -> None:
    (root / rel).write_text((root / rel).read_text() + text)


def _re_export(root: Path, extra: str = "") -> None:
    """Moves the ordering contract module's body to `_proto.py`; the contract module re-exports."""
    (root / f"{SRC}/managers/ordering/_proto.py").write_text((root / ORDERING).read_text() + extra)
    names = "Ordering, PlaceOrderCommand, PlaceOrderResult" + (", Auditing" if extra else "")
    (root / ORDERING).write_text(f"from ._proto import {names}  # noqa: F401\n")


def _finding(record: dict, surface: str, kind: str) -> dict:
    return next(f for f in record["surfaces"][surface]["findings"] if f["finding"] == kind)


def test_8_a_re_exported_protocol_matches(make_target: Target) -> None:
    root = make_target()
    _re_export(root)

    code, record = _check(root)

    assert code == 0
    assert "OrderingManager: place an order" in _matches(record, "operations")


def test_8_an_unbound_re_exported_protocol_is_a_surplus(make_target: Target) -> None:
    root = make_target()
    _re_export(root, "\n\nclass Auditing(Protocol):\n    def audit_an_order(self) -> None: ...\n")

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {
        ("operations", "surplus", "OrderingManager", "Auditing.audit_an_order"),
    }


def test_8_a_protocol_from_another_service_is_a_shortfall(make_target: Target) -> None:
    root = make_target()
    _edit(root, ORDERING, ORDERING_CLASS, "")
    _edit(
        root,
        ORDERING,
        "from typing import Protocol\n",
        "from typing import Protocol\n\n"
        "from sandbox.engines.pricing.contract import Ordering  # noqa: F401\n",
    )
    _append(root, PRICING, "\n\n" + ORDERING_CLASS)

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {
        ("operations", "shortfall", "OrderingManager", "OrderingManager: place an order"),
        ("operations", "surplus", "PricingEngine", "Ordering.place_an_order"),
    }
    assert _finding(record, "operations", "shortfall")["detail"] == (
        "Ordering resolves to sandbox.engines.pricing.contract.Ordering, "
        "outside sandbox.managers.ordering"
    )


def test_9_a_grouping_package_is_scanned_not_reported(
    make_target: Target, make_document: Callable[..., Path], capsys
) -> None:
    root = make_target()
    _package(root, "sandbox.engines.group.quoting")
    _package(root, "sandbox.engines.group.helpers")
    _append(
        root,
        "service-layout.toml",
        '\n[services.Quoting]\nlayer = "Engine"\npackage = "sandbox.engines.group.quoting"\n'
        'contract = "sandbox.engines.group.quoting.contract"\n',
    )
    make_document(root, "quoting", [("Quoting", "Engine", "none")], [("I1", "Quoting", "", "r1")])

    code, _ = _check(root)

    assert code == 2
    assert "unplaced module sandbox.engines.group.helpers" in capsys.readouterr().err


def test_3_an_exemption_package_under_a_layer_is_not_a_surplus(make_target: Target) -> None:
    root = make_target()
    _package(root, "sandbox.engines.shared")
    _append(
        root,
        "service-layout.toml",
        '\n[exemptions.shared]\npackage = "sandbox.engines.shared"\nreason = "helpers"\n',
    )

    code, record = _check(root)

    assert code == 0
    assert _not_matches(record) == set()


def test_10_a_service_declared_in_a_revising_document_is_not_a_surplus(
    make_target: Target, make_document: Callable[..., Path]
) -> None:
    root = make_target()
    _package(root, "sandbox.engines.tax")
    _append(root, "service-layout.toml", TAX_LAYOUT)
    make_document(
        root, "tax", [("TaxEngine", "Engine", "none")], [("I1", "TaxEngine", "", "r1")],
        status="revising",
    )  # fmt: skip

    code, record = _check(root)

    assert code == 0
    assert _not_matches(record) == set()
    # plumb config keeps the revising document's service too: once generated, the check agrees.
    assert main(["config", "--root", str(root)]) == 0
    assert main(["config", "--check", "--root", str(root)]) == 0


def test_10_both_checks_read_declared_from_one_function() -> None:
    """T2-D22 (10): plumb config and plumb conformance get the declared set from one function."""
    import inspect

    from plumb.config import declaration_engine
    from plumb.conformance import surfaces_engine

    for module in (declaration_engine, surfaces_engine):
        assert "declared_services(" in inspect.getsource(module), module.__name__


def test_11_an_escaped_bar_in_a_contracts_cell_matches_as_written(make_target: Target) -> None:
    root = make_target()
    _edit(root, DOC, ORDER_ROW, UNION_ROW)
    _edit(root, ORDERING, "-> PlaceOrderResult: ...", "-> PlaceOrderResult | None: ...")

    code, record = _check(root)

    assert code == 0
    assert "OrderingManager: place an order" in _matches(record, "operations")
    assert main(["config", "--check", "--root", str(root)]) == 0


def test_11_an_equivalent_annotation_is_not_normalized(make_target: Target, capsys) -> None:
    """T2-D22 (11): no new matching rule. Fix 1: a `|` in a cell renders and parses back."""
    from plumb.inputs.design_document_access import _cells

    root = make_target()
    _edit(root, DOC, ORDER_ROW, UNION_ROW)
    _edit(root, ORDERING, "from typing import Protocol", "from typing import Optional, Protocol")
    _edit(root, ORDERING, "-> PlaceOrderResult: ...", "-> Optional[PlaceOrderResult]: ...")

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {
        ("operations", "shortfall", "OrderingManager", "OrderingManager: place an order"),
        ("operations", "surplus", "OrderingManager", "Ordering.place_an_order"),
    }
    detail = _finding(record, "operations", "shortfall")["detail"]
    assert detail == "(PlaceOrderCommand) -> PlaceOrderResult | None"
    out = capsys.readouterr().out.splitlines()
    row = next(line for line in out if line.startswith("| shortfall"))
    assert _cells(row) == (
        "shortfall",
        "OrderingManager",
        "`OrderingManager: place an order`",
        detail,
    )


def test_2_json_into_a_missing_directory_is_an_input_error(make_target: Target) -> None:
    root = make_target()
    out = root / "no-such-dir" / "conformance.json"
    assert main(["conformance", DOC, "--root", str(root), "--json", str(out)]) == 2


def test_4_a_callee_with_no_layout_entry_has_its_own_detail(make_target: Target) -> None:
    root = make_target()
    _edit(root, DOC, "OrderAccess, Clock |", "OrderAccess, Clock, Ledger |")
    _edit(
        root,
        DOC,
        "| Console | Client |",
        "| Ledger | ResourceAccess | a ledger | | |\n| Console | Client |",
    )

    code, record = _check(root)

    assert code == 1
    assert _not_matches(record) == {("call_edges", "shortfall", "OrderingManager", "Ledger")}
    assert _finding(record, "call_edges", "shortfall")["detail"] == (
        "no [services.Ledger] in service-layout.toml"
    )


# T2-D33: the operations surface's population.

TAX = ("TaxEngine", "Engine", "none")
TAX_STEP = ("I1", "TaxEngine", "", "r1")
TAX_ROW = ("TaxEngine", "TaxEngine", "work out tax", "TaxFacts", "TaxPlan")


def _refer_to_tax(root: Path) -> None:
    """TaxEngine is in the layout and the code; OrderingManager calls it, so the checked document
    has a referenced row for it."""
    _package(root, "sandbox.engines.tax")
    _append(root, "service-layout.toml", TAX_LAYOUT)
    _append(root, f"{SRC}/managers/ordering/manager.py", "\nimport sandbox.engines.tax  # noqa\n")
    _edit(
        root,
        DOC,
        "PricingEngine, OrderAccess, Clock |\n",
        "PricingEngine, OrderAccess, Clock, TaxEngine |\n| TaxEngine | Engine | | | |\n",
    )


def _operations_not_checked(record: dict) -> list[tuple[str, str]]:
    return [(n["service"], n["reason"]) for n in record["surfaces"]["operations"]["not_checked"]]


def test_33_a_client_has_no_record_and_a_rowless_referenced_service_has_one(
    make_target: Target,
) -> None:
    """Eric's fixture (T2-D32): zero records for the Client, exactly one for TaxEngine."""
    root = make_target()
    _refer_to_tax(root)
    _edit(root, DOC, "| Console | Console | place an order | sku, quantity | order ID | |\n", "")

    _, record = _check(root)

    assert _not_checked(record) == {("operations", "TaxEngine", NO_ROWS)}
    assert _operations_not_checked(record) == [("TaxEngine", NO_ROWS)]
    assert "Console" not in json.dumps(record["surfaces"]["operations"])


def test_33_a_client_is_excluded_by_its_layer_not_by_a_missing_contract(
    make_target: Target,
) -> None:
    """The layout reader accepts a `contract` on a Client; the document's Layer still decides."""
    root = make_target()
    _edit(
        root,
        "service-layout.toml",
        'package = "sandbox.clients.console"\n',
        'package = "sandbox.clients.console"\ncontract = "sandbox.clients.console.contract"\n',
    )

    code, record = _check(root)

    assert code == 0
    assert _not_checked(record) == set()


@pytest.mark.parametrize("status", ["cleared", "revising"])
def test_33_a_referenced_service_with_rows_in_another_document_has_no_record(
    make_target: Target, make_document: Callable[..., Path], status: str
) -> None:
    root = make_target()
    _refer_to_tax(root)
    make_document(root, "tax", [TAX], [TAX_STEP], status=status, contracts=[TAX_ROW])

    code, record = _check(root)

    assert code == 0
    assert _not_checked(record) == set()


def test_33_a_referenced_service_with_no_layout_entry_has_no_operations_record(
    make_target: Target,
) -> None:
    """Call edges already reports the missing entry."""
    root = make_target()
    _edit(
        root,
        DOC,
        "PricingEngine, OrderAccess, Clock |\n",
        "PricingEngine, OrderAccess, Clock, TaxEngine |\n| TaxEngine | Engine | | | |\n",
    )

    _, record = _check(root)

    assert _not_matches(record) == {("call_edges", "shortfall", "OrderingManager", "TaxEngine")}
    assert _not_checked(record) == set()


def test_33_a_declaring_service_with_rows_only_in_other_documents_names_them(
    make_target: Target, make_document: Callable[..., Path]
) -> None:
    """The map touches Clock and leaves its contract alone, so its rows are in earlier maps."""
    root = make_target()
    _edit(root, DOC, "| Clock | Clock | tell the time | | datetime | |\n", "")
    row = ("Clock", "Clock", "tell the time", "", "datetime")
    for name in ("time-b", "time-a"):
        make_document(
            root, name, [("Clock", "Utility", "none")], [("I1", "Clock", "", "r1")], contracts=[row]
        )

    code, record = _check(root)

    assert code == 0
    reason = (
        "no Contracts rows in this design document; "
        "rows in docs/design/time-a.md, docs/design/time-b.md"
    )
    assert _not_checked(record) == {("operations", "Clock", reason)}


def test_33_a_layout_that_makes_a_declared_engine_a_client_is_not_checked(
    make_target: Target,
) -> None:
    """Its declared operations are not dropped in silence; `plumb config` fails on the layers."""
    root = make_target()
    _package(root, "sandbox.clients.tax")
    _append(
        root,
        "service-layout.toml",
        '\n[services.TaxEngine]\nlayer = "Client"\npackage = "sandbox.clients.tax"\n',
    )
    _edit(
        root, DOC, "| Console | Client |", "| TaxEngine | Engine | | | none |\n| Console | Client |"
    )
    _edit(
        root,
        DOC,
        "| Console | Console | place an order |",
        "| TaxEngine | TaxEngine | work out tax | TaxFacts | TaxPlan | |\n"
        "| Console | Console | place an order |",
    )

    _edit(root, DOC, "| Clients | Console | I8 |", "| Clients | Console, TaxEngine | I8 |")

    _, record = _check(root)

    reason = "service-layout.toml makes it a Client, with no contract module"
    assert _not_checked(record) == {("operations", "TaxEngine", reason)}


def test_33_a_document_that_makes_a_layout_manager_a_client_is_not_checked(
    make_target: Target,
) -> None:
    """The opposite mismatch: its declared operations are not dropped in silence either."""
    root = make_target()
    _edit(root, DOC, "| OrderingManager | Manager |", "| OrderingManager | Client |")
    _edit(root, ORDERING, "def place_an_order(", "def submit_order(")

    _, record = _check(root)

    reason = "a Client in this design document; service-layout.toml makes it a Manager"
    assert _not_checked(record) == {("operations", "OrderingManager", reason)}


def test_a_target_whose_path_holds_a_colon_is_read(tmp_path: Path) -> None:
    """The fourth review of plumb #7: the one-folder check is on the `--python-path` input, not
    on the folder conformance finds itself, whose absolute path may hold `:`."""
    import shutil

    from tests.conftest import TARGET

    root = tmp_path / "work:2026" / "target"
    shutil.copytree(TARGET, root)
    code, _ = _check(root)
    assert code == 0


def test_a_package_in_no_folder_conformance_reads_gives_conformance_s_remedy(
    make_target, capsys
) -> None:
    """Review 7, F8: the message told the user to set the python-path input, which
    `plumb conformance` does not have. It reads the root package from src/ or the repo root."""
    root = make_target()
    (root / "src").rename(root / "lib")
    code = main(["conformance", DOC, "--root", str(root)])
    err = capsys.readouterr().err
    assert code == 2, err
    assert "python-path" not in err, err
    assert "plumb conformance reads the root package from src/ or the repo root" in err, err


def test_an_ambiguous_module_is_a_refusal(make_target: Target, capsys):
    """T2-D56: conformance calls the same `refusals()`, so two files giving one name refuse it."""
    root = make_target()
    folder = root / SRC / "engines" / "pricing"
    (folder / "foo").mkdir()
    (folder / "foo" / "__init__.py").write_text("x = 1\n")
    (folder / "foo.py").write_text("x = 1\n")

    code, _ = _check(root)

    assert code == 2
    err = capsys.readouterr().err
    assert (
        f"ambiguous module sandbox.engines.pricing.foo: {SRC}/engines/pricing/foo.py and "
        f"{SRC}/engines/pricing/foo/__init__.py give this name"
    ) in err, err
