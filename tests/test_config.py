"""`plumb config` and `plumb config --check`: declarations, tiers and staleness."""

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from plumb.cli import main

# make_target, make_document, lint are provided by tests/conftest.py

EDGES = "importlinter.edges.toml"
COMPOSITION = "importlinter.composition.toml"
ALL = [
    ("Clock", "Utility", "none"),
    ("OrderAccess", "ResourceAccess", "none"),
    ("PricingEngine", "Engine", "none"),
    ("OrderingManager", "Manager", "PricingEngine, OrderAccess, Clock"),
    ("Console", "Client", "OrderingManager"),
]
TOUCH_ALL = [("I1", "Clock, OrderAccess, PricingEngine, OrderingManager, Console", "", "r1")]

Target = Callable[..., Path]
Document = Callable[..., Path]


def _generate(root: Path) -> int:
    return main(["config", "--root", str(root)])


def _check(root: Path) -> int:
    return main(["config", "--check", "--root", str(root)])


def _edges(root: Path) -> str:
    return (root / EDGES).read_text()


def _allowed(edges: str, rule_id: str) -> str:
    block = edges.split(f'id = "{rule_id}"')[1].split("[[")[0]
    return next(line for line in block.splitlines() if line.startswith("allowed_importers"))


def test_check_passes_after_generate(make_target: Target) -> None:
    root = make_target()
    assert _generate(root) == 0
    assert _check(root) == 0


def test_check_reports_missing_config(make_target: Target) -> None:
    root = make_target()
    (root / EDGES).unlink()
    assert _check(root) == 1


def test_check_reports_a_hand_edit(make_target: Target) -> None:
    root = make_target()
    _generate(root)
    (root / EDGES).write_text(_edges(root).replace('"sandbox.clients.console", ', ""))
    assert _check(root) == 1


def _header(edges: str) -> list[str]:
    return [line for line in edges.split("[tool.importlinter]")[0].splitlines() if line]


def test_header_does_not_list_the_composition_root_as_an_exemption(make_target: Target) -> None:
    # The composition root is the subject of each implementation rule, not an exemption.
    root = make_target()
    _generate(root)
    header = _header(_edges(root))
    assert header[-2].startswith("# Composition root, sandbox.composition: ")
    assert header[-1] == "# Exemptions (DB-D22): none."
    layout = root / "service-layout.toml"
    layout.write_text(
        layout.read_text() + '\n[exemptions.reports]\npackage = "sandbox.reports"\nreason = "R."\n'
    )
    _generate(root)
    header = _header(_edges(root))
    assert header[-3].startswith("# Composition root, sandbox.composition: ")
    assert header[-2:] == [
        "# Exemptions, each with its reason (DB-D22):",
        "# - sandbox.reports: R.",
    ]


def test_check_reports_a_new_declared_call(
    make_target: Target, make_document: Document, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_target(keep_docs=False)
    make_document(root, "skeleton", ALL, TOUCH_ALL)
    _generate(root)
    services = [(s, layer, "OrderAccess" if s == "PricingEngine" else c) for s, layer, c in ALL]
    make_document(root, "skeleton", services, TOUCH_ALL)
    assert _check(root) == 1
    out = capsys.readouterr().out
    assert "importlinter.edges.toml is stale" in out
    assert '+allowed_importers = ["sandbox.managers.ordering", "sandbox.engines.pricing"' in out


def test_withdrawn_touches_still_declare(make_target: Target, make_document: Document) -> None:
    root = make_target(keep_docs=False)
    make_document(
        root,
        "skeleton",
        ALL,
        [
            ("I1", "OrderAccess, PricingEngine, OrderingManager, Console", "", "r1"),
            ("I2", "Clock", "", "r1, withdrawn r2"),
        ],
    )
    assert _generate(root) == 0
    assert 'id = "Clock-contract"' in _edges(root)


def test_referenced_row_is_not_a_declaration(make_target: Target, make_document: Document) -> None:
    root = make_target(keep_docs=False)
    make_document(
        root,
        "console",
        [("Console", "Client", "OrderingManager"), ("OrderingManager", "Manager", None)],
        [("I1", "Console", "", "r1")],
    )
    assert _generate(root) == 0
    edges = _edges(root)
    assert 'id = "Console-implementation"' in edges
    assert "OrderingManager-contract" not in edges
    assert (
        "# Rules only (in no cleared document; composition rules only): OrderingManager, " in edges
    )


def test_latest_declaration_follows_cross_map_depends_on(
    make_target: Target, make_document: Document
) -> None:
    root = make_target(keep_docs=False)
    make_document(root, "first", ALL, TOUCH_ALL)
    make_document(
        root,
        "second",
        [("PricingEngine", "Engine", "OrderAccess"), ("OrderAccess", "ResourceAccess", None)],
        [("I1", "PricingEngine", "first:I1", "r1")],
    )
    assert _generate(root) == 0
    assert '"sandbox.engines.pricing"' in _allowed(_edges(root), "OrderAccess-contract")


def test_unordered_disagreement_fails(
    make_target: Target, make_document: Document, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_target(keep_docs=False)
    make_document(root, "first", ALL, TOUCH_ALL)
    make_document(
        root,
        "second",
        [("PricingEngine", "Engine", "OrderAccess"), ("OrderAccess", "ResourceAccess", None)],
        [("I1", "PricingEngine", "", "r1")],
    )
    assert _generate(root) == 2
    assert "neither document comes after the other" in capsys.readouterr().err


def test_unordered_agreement_passes(make_target: Target, make_document: Document) -> None:
    root = make_target(keep_docs=False)
    make_document(root, "first", ALL, TOUCH_ALL)
    make_document(
        root, "second", [("PricingEngine", "Engine", "none")], [("I1", "PricingEngine", "", "r1")]
    )
    assert _generate(root) == 0


def test_revising_document_keeps_committed_rules(
    make_target: Target, make_document: Document
) -> None:
    root = make_target(keep_docs=False)
    make_document(root, "skeleton", ALL, TOUCH_ALL)
    _generate(root)
    before = _edges(root)
    services = [(s, layer, "OrderAccess" if s == "PricingEngine" else c) for s, layer, c in ALL]
    make_document(root, "skeleton", services, TOUCH_ALL, status="revising")
    assert _check(root) == 0
    _generate(root)
    after = _edges(root)
    for rule in ("OrderAccess-contract", "PricingEngine-implementation", "Console-implementation"):
        assert (
            after.split(f'id = "{rule}"')[1].split("\n\n")[0]
            == before.split(f'id = "{rule}"')[1].split("\n\n")[0]
        )


def test_layer_disagreement_fails(
    make_target: Target, make_document: Document, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_target(keep_docs=False)
    services = [(s, "Utility" if s == "PricingEngine" else layer, c) for s, layer, c in ALL]
    make_document(root, "skeleton", services, TOUCH_ALL)
    assert _check(root) == 2
    assert "the design document is authoritative (T2-D3)" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("services", "fmt", "message"),
    [
        (ALL, "wayfinder-design/1", "plumb reads wayfinder-design/2 only"),
        ([(s, layer, None if s == "Clock" else c) for s, layer, c in ALL], None, "blank `Calls`"),
        (ALL + [("Billing", "Manager", "none")], None, "Billing has no [services.Billing]"),
    ],
    ids=["version-1", "blank-calls", "not-in-layout"],
)
def test_bad_input_fails(
    make_target: Target,
    make_document: Document,
    capsys: pytest.CaptureFixture[str],
    services: list,
    fmt: str | None,
    message: str,
) -> None:
    root = make_target(keep_docs=False)
    touches = ", ".join(s for s, _, _ in services)
    make_document(
        root, "skeleton", services, [("I1", touches, "", "r1")], fmt=fmt or "wayfinder-design/2"
    )
    assert _generate(root) == 2
    assert message in capsys.readouterr().err


def test_declared_queued_manager_call_is_allowed(
    make_target: Target,
    make_document: Document,
    lint: Callable[[Path, str], subprocess.CompletedProcess[str]],
) -> None:
    root = make_target(keep_docs=False)
    billing = root / "src" / "sandbox" / "managers" / "billing"
    billing.mkdir()
    (billing / "__init__.py").write_text("")
    (billing / "contract.py").write_text("")
    (billing / "manager.py").write_text("import sandbox.managers.ordering.contract\n")
    with (root / "service-layout.toml").open("a") as f:
        f.write(
            '\n[services.BillingManager]\nlayer = "Manager"\npackage = "sandbox.managers.billing"\n'
            'contract = "sandbox.managers.billing.contract"\n'
        )
    services = ALL + [("BillingManager", "Manager", "OrderingManager (queued)")]
    touches = ", ".join(s for s, _, _ in services)
    make_document(root, "skeleton", services, [("I1", touches, "", "r1")])
    assert _generate(root) == 0
    assert lint(root, COMPOSITION).returncode == 0
    assert lint(root, EDGES).returncode == 0


def test_committed_target_configs_are_current() -> None:
    """The test target's committed configs, which CI's `action` job checks, are current."""
    target = Path(__file__).parent / "fixtures" / "target"
    assert _check(target) == 0, "run `uv run plumb config --root tests/fixtures/target`"
