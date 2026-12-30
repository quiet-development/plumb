"""`plumb check`: the composition and edge rules, with the import-direction step's own rules
before lint-imports (T2-D36, T2-D47).

A service declared in a cleared document before its package exists is a normal mid-map state
(T2-D47). The config keeps its contracts; the check skips a contract whose protected package is
absent and reports it as not checked (not a finding). At `v0.4.0`, lint-imports stopped on it.
"""

import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from plumb.cli import main
from plumb.conformance.surfaces_engine import STRANDED

# make_target, make_document, lint are provided by tests/conftest.py

Lint = Callable[[Path, str], subprocess.CompletedProcess[str]]
EDGES = "importlinter.edges.toml"
COMPOSITION = "importlinter.composition.toml"
REFUNDS = (
    '\n[services.RefundsEngine]\nlayer = "Engine"\npackage = "sandbox.engines.refunds"\n'
    'contract = "sandbox.engines.refunds.contract"\n\n'
    '[services.RefundsEngine.contracts]\nRefundsEngine = "RefundsEngine"\n'
)
NOT_BUILT = "package sandbox.engines.refunds not built"
BILLING = (
    '\n[services.BillingManager]\nlayer = "Manager"\npackage = "sandbox.managers.billing"\n'
    'contract = "sandbox.managers.billing.contract"\n\n'
    '[services.BillingManager.contracts]\nBillingManager = "Billing"\n'
)


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    try:
        code = main(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
    out = capsys.readouterr()
    return code, out.out + out.err


def _check(root: Path, rules: str, capsys) -> tuple[int, str]:
    return _run(["check", rules, "--root", str(root), "--python-path", "src"], capsys)


@pytest.fixture
def declared_not_built(make_target, make_document) -> Path:
    """State B: a cleared document declares RefundsEngine; its layout entry exists; no package."""
    root = make_target()
    layout = root / "service-layout.toml"
    layout.write_text(layout.read_text() + REFUNDS, encoding="utf-8")
    make_document(
        root,
        "refunds",
        [("RefundsEngine", "Engine", "none")],
        [("I1", "RefundsEngine", "", "")],
        contracts=[("RefundsEngine", "RefundsEngine", "price a refund", "RefundFacts", "Plan")],
    )
    assert main(["config", "--root", str(root)]) == 0
    return root


def test_lint_imports_alone_stops_on_a_declared_package_not_built(
    declared_not_built: Path, lint: Lint
) -> None:
    """The `v0.4.0` failure: the required check is red at every service-creating Publish."""
    result = lint(declared_not_built, EDGES)
    assert result.returncode != 0
    assert '"sandbox.engines.refunds" not present in the graph' in result.stdout + result.stderr


def test_the_config_keeps_the_contracts_of_an_absent_package(declared_not_built: Path) -> None:
    """T2-D47: the config is a function of the documents and the layout, not of the tree."""
    edges = (declared_not_built / EDGES).read_text()
    assert 'id = "RefundsEngine-contract"' in edges
    assert 'id = "RefundsEngine-implementation"' in edges
    assert main(["config", "--check", "--root", str(declared_not_built)]) == 0


def test_check_skips_a_contract_whose_protected_package_is_absent(
    declared_not_built: Path, capsys
) -> None:
    code, out = _check(declared_not_built, "edge-rules", capsys)
    assert code == 0, out
    for contract in ("RefundsEngine-contract", "RefundsEngine-implementation"):
        assert f"not checked (not a finding): {contract}" in out, out
    assert "PricingEngine contract: declared callers only KEPT" in out, out


def test_check_runs_the_composition_rules_on_the_same_tree(
    declared_not_built: Path, capsys
) -> None:
    code, out = _check(declared_not_built, "composition-rules", capsys)
    assert code == 0, out
    assert "plumb imports:" in out and "Contracts: 6 kept, 0 broken." in out, out


def test_a_skip_hides_no_break_in_a_built_package(declared_not_built: Path, capsys) -> None:
    engine = declared_not_built / "src/sandbox/engines/pricing/engine.py"
    engine.write_text(engine.read_text() + "import sandbox.access.orders.contract\n")
    code, out = _check(declared_not_built, "edge-rules", capsys)
    assert code == 1, out
    assert "BROKEN" in out


def test_a_package_built_under_another_name_is_refused(declared_not_built: Path, capsys) -> None:
    """Juval's table: the skip is safe only with T2-D36 (2). The layout says `refunds`; the
    increment built `refund`, which no entry places."""
    package = declared_not_built / "src/sandbox/engines/refund"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "engine.py").write_text("X = 1\n")
    code, out = _check(declared_not_built, "composition-rules", capsys)
    assert code == 2, out
    assert "unplaced module sandbox.engines.refund" in out


def test_an_absent_caller_is_dropped_from_a_built_service_s_importers(
    make_target, make_document, lint: Lint, capsys
) -> None:
    """A declared caller not yet built imports nothing; lint-imports alone stops on it."""
    root = make_target()
    layout = root / "service-layout.toml"
    layout.write_text(layout.read_text() + BILLING, encoding="utf-8")
    make_document(
        root,
        "billing",
        [("BillingManager", "Manager", "PricingEngine"), ("PricingEngine", "Engine", None)],
        [("I1", "BillingManager", "", "")],
    )
    assert main(["config", "--root", str(root)]) == 0
    assert "sandbox.managers.billing" in (root / EDGES).read_text()
    assert '"sandbox.managers.billing" not present in the graph' in lint(root, EDGES).stdout
    code, out = _check(root, "edge-rules", capsys)
    assert code == 0, out
    assert "PricingEngine contract: declared callers only KEPT" in out, out
    assert "not checked (not a finding): BillingManager-contract" in out, out


def test_a_refusal_stops_check_before_lint_imports(make_target, capsys) -> None:
    root = make_target()
    stray = root / "src/sandbox/engines/pricing/helpers"
    stray.mkdir()
    (stray / "util.py").write_text("X = 1\n")
    code, out = _check(root, "composition-rules", capsys)
    assert code == 2, out
    assert "unread file" in out and "Contracts:" not in out


def test_the_clean_tree_passes_both(make_target, capsys) -> None:
    root = make_target()
    for rules in ("composition-rules", "edge-rules"):
        code, out = _check(root, rules, capsys)
        assert code == 0, out
        assert "not checked" not in out


def test_conformance_reports_a_declared_service_never_built_as_a_shortfall(
    declared_not_built: Path, tmp_path: Path, capsys
) -> None:
    """Juval (2026-12-21), T2-D47 amended: conformance runs on a delivered map, where a
    declared service with no package is the shortfall it exists to catch. `plumb check` still
    skips it (the test above); the verdict differs by checkpoint, the classification doesn't."""
    record_path = tmp_path / "record.json"
    argv = ["conformance", "docs/design/refunds.md", "--root", str(declared_not_built)]
    code, out = _run([*argv, "--json", str(record_path)], capsys)
    assert code == 1, out
    modules = json.loads(record_path.read_text())["surfaces"]["modules"]
    assert {
        (f["finding"], f["service"], f["subject"], f["detail"]) for f in modules["findings"]
    } == {("shortfall", "RefundsEngine", "sandbox.engines.refunds", NOT_BUILT)}, out
    assert modules["not_checked"] == []


def _strand(root: Path) -> None:
    """refunds.md: RefundsEngine is introduced by I1, and I1 is withdrawn (a stranded service)."""
    doc = root / "docs/design/refunds.md"
    lines = []
    for line in doc.read_text().splitlines():
        if line.startswith("| RefundsEngine | Engine |"):
            line = "| RefundsEngine | Engine | | I1 | none |"
        elif line.startswith("| I1 |"):
            line = line.rstrip().removesuffix("|").rstrip() + " r1, withdrawn r2 |"
        lines.append(line)
    doc.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_a_stranded_service_never_built_is_not_checked(
    declared_not_built: Path, tmp_path: Path, capsys
) -> None:
    """Its row can't be removed and the document can't say it was built (T2-D16): a shortfall
    would be a red the planner can't clear. The one unbuilt service conformance doesn't fail."""
    _strand(declared_not_built)
    record_path = tmp_path / "record.json"
    argv = ["conformance", "docs/design/refunds.md", "--root", str(declared_not_built)]
    code, out = _run([*argv, "--json", str(record_path)], capsys)
    assert code == 0, out
    modules = json.loads(record_path.read_text())["surfaces"]["modules"]
    assert [(n["service"], n["reason"]) for n in modules["not_checked"]] == [
        ("RefundsEngine", f"{NOT_BUILT}; {STRANDED}")
    ], out


# The review of 67a5ace.


def test_a_built_service_s_missing_contract_module_is_not_skipped(make_target, capsys) -> None:
    """Only a layout service package that is not built is skipped; a misnamed module is not."""
    root = make_target()
    layout = root / "service-layout.toml"
    layout.write_text(
        layout.read_text().replace(
            'contract = "sandbox.engines.pricing.contract"',
            'contract = "sandbox.engines.pricing.contracts"',
        ),
        encoding="utf-8",
    )
    assert main(["config", "--root", str(root)]) == 0
    code, out = _check(root, "edge-rules", capsys)
    assert code == 2, out
    assert "sandbox.engines.pricing.contracts" in out and "not checked" not in out, out


def test_edge_rules_refuse_a_package_built_under_another_name(
    declared_not_built: Path, capsys
) -> None:
    package = declared_not_built / "src/sandbox/engines/refund"
    package.mkdir()
    (package / "__init__.py").write_text("")
    code, out = _check(declared_not_built, "edge-rules", capsys)
    assert code == 2, out
    assert "unplaced module sandbox.engines.refund" in out
    assert "Contracts:" not in out


def test_edge_rules_print_no_import_finding(make_target, capsys) -> None:
    """The edge-rules job reports the edge rules only; composition-rules reports the findings."""
    root = make_target()
    engine = root / "src/sandbox/engines/pricing/engine.py"
    engine.write_text(engine.read_text() + "__import__('os')\n")
    code, out = _check(root, "edge-rules", capsys)
    assert code == 0, out
    assert "dynamic import" not in out


def _call_refunds(root: Path) -> None:
    doc = root / "docs/design/skeleton.md"
    doc.write_text(
        doc.read_text()
        .replace(
            "| I7 | PricingEngine, OrderAccess, Clock |",
            "| I7 | PricingEngine, OrderAccess, Clock, RefundsEngine |",
        )
        .replace(
            "| Console | Client | the console's prompts | I9 | OrderingManager |\n",
            "| Console | Client | the console's prompts | I9 | OrderingManager |\n"
            "| RefundsEngine | Engine | | | |\n",
        ),
        encoding="utf-8",
    )


def _call_edges(root: Path, tmp_path: Path, capsys) -> tuple[int, dict, str]:
    record_path = tmp_path / "skeleton.json"
    argv = ["conformance", "docs/design/skeleton.md", "--root", str(root)]
    code, out = _run([*argv, "--json", str(record_path)], capsys)
    return code, json.loads(record_path.read_text())["surfaces"]["call_edges"], out


def test_an_edge_to_a_callee_never_built_is_a_shortfall(
    declared_not_built: Path, tmp_path: Path, capsys
) -> None:
    _call_refunds(declared_not_built)
    code, edges, out = _call_edges(declared_not_built, tmp_path, capsys)
    assert code == 1, out
    assert ("shortfall", "OrderingManager", "RefundsEngine") in {
        (f["finding"], f["service"], f["subject"]) for f in edges["findings"]
    }, out


def test_an_edge_to_a_stranded_callee_never_built_is_not_checked(
    declared_not_built: Path, tmp_path: Path, capsys
) -> None:
    _call_refunds(declared_not_built)
    _strand(declared_not_built)
    _, edges, out = _call_edges(declared_not_built, tmp_path, capsys)
    assert not any(f["subject"] == "RefundsEngine" for f in edges["findings"]), out
    assert [n["reason"] for n in edges["not_checked"]] == [
        f"calls RefundsEngine: {NOT_BUILT}; {STRANDED}"
    ], out


# The review of c5f8b6c: the rule, not the cases. lint-imports gets only modules in the graph.


def test_an_absent_exemption_importer_is_a_refusal(make_target, capsys) -> None:
    """An exemption answers code that exists; absent, it is misnamed or stale, not a mid-map
    state (T2-D50, Juval). f31344e dropped it; only an unbuilt service package is dropped."""
    root = make_target()
    layout = root / "service-layout.toml"
    layout.write_text(
        layout.read_text()
        + '\n[exemptions.Shared]\npackage = "sandbox.utilities.shared"\nreason = "x"\n',
        encoding="utf-8",
    )
    assert main(["config", "--root", str(root)]) == 0
    assert "sandbox.utilities.shared" in (root / EDGES).read_text()
    code, out = _check(root, "edge-rules", capsys)
    assert code == 2, out
    assert "sandbox.utilities.shared not in the import graph" in out, out


def test_a_misnamed_composition_root_is_a_refusal(make_target, capsys) -> None:
    """Review 7, F5: a missing importer outside an unbuilt service package was dropped, so
    edge-rules broke every implementation contract (exit 1) instead of naming it (T2-D50)."""
    root = make_target()
    layout = root / "service-layout.toml"
    layout.write_text(
        layout.read_text().replace('"sandbox.composition"', '"sandbox.composer"'), encoding="utf-8"
    )
    assert main(["config", "--root", str(root)]) == 0
    code, out = _check(root, "edge-rules", capsys)
    assert code == 2, out
    assert "sandbox.composer not in the import graph" in out, out


def test_a_partly_unbuilt_protected_list_keeps_the_built_module(
    declared_not_built: Path, capsys
) -> None:
    from plumb.imports.rules_engine import ImportRulesEngine
    from plumb.inputs.service_layout_access import ServiceLayoutAccess

    layout = ServiceLayoutAccess(declared_not_built).read()
    contract = {
        "id": "both",
        "type": "protected",
        "protected_modules": ["sandbox.engines.pricing", "sandbox.engines.refunds"],
        "allowed_importers": ["sandbox.composition"],
    }
    config = {"tool": {"importlinter": {"root_package": "sandbox", "contracts": [contract]}}}
    runnable, skipped, missing = ImportRulesEngine().runnable(
        config, layout, frozenset({"sandbox", "sandbox.engines.pricing", "sandbox.composition"})
    )
    kept = runnable["tool"]["importlinter"]["contracts"]
    assert kept[0]["protected_modules"] == ["sandbox.engines.pricing"]
    assert not skipped and not missing


def test_an_edge_to_an_undeclared_unbuilt_callee_stays_a_shortfall(
    make_target, tmp_path: Path, capsys
) -> None:
    root = make_target()
    layout = root / "service-layout.toml"
    layout.write_text(layout.read_text() + REFUNDS, encoding="utf-8")
    doc = root / "docs/design/skeleton.md"
    doc.write_text(
        doc.read_text()
        .replace(
            "| I7 | PricingEngine, OrderAccess, Clock |",
            "| I7 | PricingEngine, OrderAccess, Clock, RefundsEngine |",
        )
        .replace(
            "| Console | Client | the console's prompts | I9 | OrderingManager |\n",
            "| Console | Client | the console's prompts | I9 | OrderingManager |\n"
            "| RefundsEngine | Engine | | | |\n",
        ),
        encoding="utf-8",
    )
    argv = ["conformance", "docs/design/skeleton.md", "--root", str(root)]
    code, out = _run(argv, capsys)
    assert code == 1, out
    assert "RefundsEngine" in out and "shortfall" in out


def test_a_missing_layer_package_is_a_refusal(make_target) -> None:
    """The rule covers every module a contract names, a layer included (review of f31344e)."""
    from plumb.imports.rules_engine import ImportRulesEngine
    from plumb.inputs.service_layout_access import ServiceLayoutAccess

    layout = ServiceLayoutAccess(make_target()).read()
    contract = {
        "id": "layers",
        "type": "layers",
        "containers": ["sandbox"],
        "layers": ["managers | clients", "engines", "(optional)", "utilities"],
    }
    config = {"tool": {"importlinter": {"root_package": "sandbox", "contracts": [contract]}}}
    graph = frozenset({"sandbox", "sandbox.managers", "sandbox.clients", "sandbox.engines"})
    _, _, missing = ImportRulesEngine().runnable(config, layout, graph)
    assert missing == ("sandbox.utilities",)


def test_a_missing_layer_package_says_to_create_it(make_target, capsys) -> None:
    """Review 7, F9: a [layers] package with no folder is no misnamed service; the remedy
    is to create it or fix its name in [layers], not "check the service layout's names"."""
    import shutil

    root = make_target()
    shutil.rmtree(root / "src" / "sandbox" / "utilities")
    assert main(["config", "--root", str(root)]) == 0
    code, out = _check(root, "composition-rules", capsys)
    assert code == 2, out
    assert "layer package sandbox.utilities does not exist" in out, out
    assert "create it (a folder with an __init__.py) or fix its name in [layers]" in out, out
    assert "check the service layout's names" not in out, out


def test_a_config_plumb_can_t_read_is_a_refusal(make_target, capsys) -> None:
    root = make_target()
    (root / EDGES).write_bytes(b"\xff\xfe not utf-8\n")
    code, out = _check(root, "edge-rules", capsys)
    assert code == 2, out
    assert f"{EDGES}: not UTF-8" in out


@pytest.fixture
def dotted_root(make_target) -> Path:
    """The test target with a dotted root package (a namespace portion): `company.sandbox` in
    src/company/sandbox, with no `__init__.py` in src/company."""
    root = make_target()
    (root / "src/company").mkdir()
    (root / "src/sandbox").rename(root / "src/company/sandbox")
    for path in [*root.rglob("*.py"), *root.rglob("*.toml")]:
        text = path.read_text(encoding="utf-8")
        path.write_text(re.sub(r"(?<![\w.])sandbox(?=[.\"])", "company.sandbox", text))
    assert main(["config", "--root", str(root)]) == 0
    return root


def test_a_dotted_root_package_is_checked(dotted_root: Path, capsys) -> None:
    """At `v0.4.0`, lint-imports read this tree; the package folder is one folder per segment."""
    for rules in ("composition-rules", "edge-rules"):
        code, out = _check(dotted_root, rules, capsys)
        assert code == 0, out
    code, out = _run(["conformance", "docs/design/skeleton.md", "--root", str(dotted_root)], capsys)
    assert code == 0, out


def test_a_dotted_root_s_sibling_is_outside_it(dotted_root: Path, capsys) -> None:
    """An import of the root's own modules is not escaping; one of its namespace sibling is."""
    (dotted_root / "src/company/other.py").write_text("X = 1\n")
    engine = dotted_root / "src/company/sandbox/engines/pricing/engine.py"
    engine.write_text(
        engine.read_text()
        + "import company.sandbox.engines.pricing.contract\nimport company.other\n"
    )
    code, out = _check(dotted_root, "composition-rules", capsys)
    assert code == 1, out
    assert "`company.other` names `src/company/other.py`" in out, out
    assert "`company.sandbox.engines.pricing.contract`" not in out, out


def test_a_relative_import_past_a_dotted_root_is_escaping(dotted_root: Path, capsys) -> None:
    """`from .... import other` in engines/pricing climbs to `company`, a namespace sibling;
    grimp drops it as external, so only the escaping-import rule can see it."""
    (dotted_root / "src/company/other.py").write_text("X = 1\n")
    engine = dotted_root / "src/company/sandbox/engines/pricing/engine.py"
    engine.write_text(engine.read_text() + "from .... import other\nfrom . import contract\n")
    code, out = _check(dotted_root, "composition-rules", capsys)
    assert code == 1, out
    assert "`company.other` names `src/company/other.py`" in out, out
    assert out.count("escaping import:") == 1, out


def test_a_dotted_root_under_a_regular_package_is_refused_before_its_code_runs(
    dotted_root: Path, tmp_path: Path, capsys
) -> None:
    """grimp and lint-imports take only namespace parents; at `v0.4.0` lint-imports failed too.
    plumb refuses first, with the reason, so the parent's `__init__.py` never runs."""
    ran = tmp_path / "ran"
    (dotted_root / "src/company/__init__.py").write_text(f"open({str(ran)!r}, 'w').close()\n")
    for rules in ("composition-rules", "edge-rules"):
        code, out = _check(dotted_root, rules, capsys)
        assert code == 2, out
        assert "company is a regular package (src/company/__init__.py)" in out, out
    assert not ran.exists()


def test_a_client_reaching_an_engine_through_src_is_an_escaping_import(make_target, capsys) -> None:
    """The third review of plumb #7: lint-imports reads `src.sandbox...` as external, so only
    the escaping-import rule sees it; composition-rules reports it, edge-rules does not."""
    root = make_target()
    console = next((root / "src/sandbox/clients/console").glob("*.py"))
    console.write_text(console.read_text() + "from src.sandbox.engines.pricing import engine\n")
    code, out = _check(root, "composition-rules", capsys)
    assert code == 1, out
    assert "Import it as `sandbox.engines.pricing.engine`." in out, out


def test_a_relative_import_of_a_dotted_root_itself_is_not_escaping(dotted_root: Path, capsys):
    """`from .... import sandbox` names `company.sandbox`, the root package: not escaping."""
    engine = dotted_root / "src/company/sandbox/engines/pricing/engine.py"
    engine.write_text(engine.read_text() + "from .... import sandbox\n")
    code, out = _check(dotted_root, "composition-rules", capsys)
    assert code == 0, out


def test_an_exemption_below_a_non_service_folder_is_placed(make_target, capsys) -> None:
    """T2-D22 (9) as amended (2026-12-21): `sandbox.engines.common` is a grouping package, the
    ancestor of an exemption, not unplaced; anything else beside the exemption still is."""
    root = make_target()
    for package in ("engines/common", "engines/common/helpers"):
        (root / "src/sandbox" / package).mkdir()
        (root / "src/sandbox" / package / "__init__.py").write_text("")
    layout = root / "service-layout.toml"
    layout.write_text(
        layout.read_text() + '\n[exemptions.helpers]\npackage = "sandbox.engines.common.helpers"'
        '\nreason = "shared helpers"\n',
        encoding="utf-8",
    )
    assert main(["config", "--root", str(root)]) == 0
    for rules in ("composition-rules", "edge-rules"):
        code, out = _check(root, rules, capsys)
        assert code == 0, out
    (root / "src/sandbox/engines/common/other.py").write_text("X = 1\n")
    code, out = _check(root, "composition-rules", capsys)
    assert code == 2, out
    assert "unplaced module sandbox.engines.common.other" in out, out


@pytest.mark.skipif(sys.version_info >= (3, 14), reason="needs a Python older than 3.14's syntax")
def test_newer_syntax_is_refused_only_where_plumb_must_parse(make_target, tmp_path, capsys):
    """The fourth review of plumb #7: `except A, B:` (3.14) on an older plumb. grimp's own parser
    reads it, so edge-rules and conformance, which need only paths and the graph, run as at
    v0.4.0; composition-rules, whose escaping and dynamic imports need the parse, refuses."""
    root = make_target()
    engine = root / "src/sandbox/engines/pricing/engine.py"
    engine.write_text(
        engine.read_text() + "\n\ndef _e():\n    try:\n        pass\n"
        "    except ValueError, TypeError:\n        pass\n"
    )
    code, out = _check(root, "edge-rules", capsys)
    assert code == 0, out
    record = tmp_path / "record.json"
    argv = ["conformance", "docs/design/skeleton.md", "--root", str(root), "--json", str(record)]
    code, out = _run(argv, capsys)
    assert code == 0, out
    code, out = _check(root, "composition-rules", capsys)
    assert code == 2, out
    assert "can't parse it with Python" in out, out


def test_a_withdrawn_introducer_with_a_live_toucher_is_not_stranded(
    declared_not_built: Path, tmp_path: Path, capsys
) -> None:
    """The fourth review of plumb #7: stranded means no live row touches the service too
    (DESIGN-FORMAT; design-to-board's check 9). A live I2 touches RefundsEngine, so its missing
    package is a shortfall, not Not checked."""
    _strand(declared_not_built)
    doc = declared_not_built / "docs/design/refunds.md"
    lines = doc.read_text().splitlines()
    i1 = next(n for n, line in enumerate(lines) if line.startswith("| I1 |"))
    lines.insert(i1 + 1, "| I2 | I2: work | | | RefundsEngine | I1 | 1 | scratch:x.md | r2 |")
    doc.write_text("\n".join(lines) + "\n", encoding="utf-8")
    record_path = tmp_path / "record.json"
    argv = ["conformance", "docs/design/refunds.md", "--root", str(declared_not_built)]
    code, out = _run([*argv, "--json", str(record_path)], capsys)
    assert code == 1, out
    modules = json.loads(record_path.read_text())["surfaces"]["modules"]
    assert ("shortfall", "RefundsEngine") in {
        (f["finding"], f["service"]) for f in modules["findings"]
    }, out
    assert modules["not_checked"] == [], out


def test_a_checkout_path_with_a_colon_is_checked(make_target, tmp_path: Path, capsys) -> None:
    """The fifth review of plumb #7: lint-imports' PYTHONPATH held the absolute folder, which a
    `:` in the checkout path split, so lint-imports couldn't find the package (exit 1)."""
    import shutil

    root = tmp_path / "work:2026" / "target"
    shutil.copytree(make_target(), root)
    for rules in ("composition-rules", "edge-rules"):
        code, out = _check(root, rules, capsys)
        assert code == 0, out


def test_lint_imports_reads_the_package_plumb_read(make_target, capsys) -> None:
    """The fifth review of plumb #7: lint-imports puts its working directory first on sys.path.
    Run from the repo root, a root-level `sandbox/` shadowed `src/sandbox`, so the rules ran on
    another copy than the one the refusals and skips were computed on."""
    root = make_target()
    (root / "sandbox").mkdir()
    (root / "sandbox" / "__init__.py").write_text("")
    for rules in ("composition-rules", "edge-rules"):
        code, out = _check(root, rules, capsys)
        assert code == 0, out
    assert "Contracts: 6 kept, 0 broken." in _check(root, "composition-rules", capsys)[1]


def test_stranded_is_read_across_every_declaring_document(
    declared_not_built: Path, make_document, tmp_path: Path, capsys
) -> None:
    """The fifth and sixth reviews of plumb #7 (T2-D48 (5) as amended): refunds.md strands
    RefundsEngine, but refunds-2.md declares it with a live increment, so it is expected built.
    Every report gives the missing package one verdict, a shortfall: refunds-2.md's and
    refunds.md's modules surfaces, and skeleton.md's edge to it."""
    _strand(declared_not_built)
    make_document(
        declared_not_built,
        "refunds-2",
        [("RefundsEngine", "Engine", "none")],
        [("I1", "RefundsEngine", "", "r1")],
    )
    _call_refunds(declared_not_built)

    def conformance(doc: str) -> tuple[int, dict, str]:
        record_path = tmp_path / f"{doc}.json"
        argv = ["conformance", f"docs/design/{doc}.md", "--root", str(declared_not_built)]
        code, out = _run([*argv, "--json", str(record_path)], capsys)
        return code, json.loads(record_path.read_text())["surfaces"], out

    code, surfaces, out = conformance("refunds-2")
    assert code == 1, out
    assert ("shortfall", "RefundsEngine") in {
        (f["finding"], f["service"]) for f in surfaces["modules"]["findings"]
    }, out
    _, surfaces, out = conformance("skeleton")
    assert ("shortfall", "OrderingManager", "RefundsEngine") in {
        (f["finding"], f["service"], f["subject"]) for f in surfaces["call_edges"]["findings"]
    }, out
    code, surfaces, out = conformance("refunds")
    assert code == 1, out
    assert ("shortfall", "RefundsEngine") in {
        (f["finding"], f["service"]) for f in surfaces["modules"]["findings"]
    }, out
    assert surfaces["modules"]["not_checked"] == [], out


# The sixth review of plumb #7 (T2-D39 as amended 2026-12-23, Eric): a plain module under a
# layer is refused too, and the refusal names it a module and gives one remedy per kind of code.


def test_a_plain_module_under_a_layer_is_an_unplaced_module(make_target, capsys) -> None:
    root = make_target()
    (root / "src/sandbox/engines/errors.py").write_text("class EngineError(Exception): ...\n")
    for rules in ("composition-rules", "edge-rules"):
        code, out = _check(root, rules, capsys)
        assert code == 2, out
        assert "unplaced module sandbox.engines.errors" in out, out
        assert "unplaced package" not in out, out
        assert "add an [exemptions] entry with its reason" in out, out
        assert "move it into a service's package" in out, out


def test_an_exempt_plain_module_passes_both(make_target, capsys) -> None:
    root = make_target()
    (root / "src/sandbox/engines/errors.py").write_text("class EngineError(Exception): ...\n")
    engine = root / "src/sandbox/engines/pricing/engine.py"
    engine.write_text(engine.read_text() + "from sandbox.engines.errors import EngineError\n")
    layout = root / "service-layout.toml"
    layout.write_text(
        layout.read_text()
        + '\n[exemptions.errors]\npackage = "sandbox.engines.errors"\nreason = "Shared."\n',
        encoding="utf-8",
    )
    assert main(["config", "--root", str(root)]) == 0
    for rules in ("composition-rules", "edge-rules"):
        code, out = _check(root, rules, capsys)
        assert code == 0, out


def test_the_docs_say_edge_rules_also_refuses(capsys) -> None:
    """Review 7, F3: edge-rules runs the refusals too (exit 2); the help, action.yml and
    the README said only composition-rules did."""
    with pytest.raises(SystemExit):
        main(["check", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "Both rules first run the refusals (exit 2)" in help_text, help_text
    root = Path(__file__).resolve().parents[1]
    action = " ".join((root / "action.yml").read_text(encoding="utf-8").split())
    assert "Both first run the refusals of `plumb imports` (exit 2)" in action, action
    readme = (root / "README.md").read_text(encoding="utf-8")
    row = next(line for line in readme.splitlines() if line.startswith("| `plumb check edge"))
    assert "(exit 2)" in row, row


# The eighth review of 066a8c2, F3 (T2-D55): the config copy lint-imports reads is TOML.

EVERY_HARD = "".join(chr(c) for c in [*range(0x20), 0x7F]) + '"\\é😀\n\t end'


def test_the_copy_lint_imports_reads_round_trips() -> None:
    """json.dumps wrote `\\ud83d\\ude00` for an astral char, which TOML refuses."""
    import tomllib

    from plumb.imports.lint_access import _toml

    config = {
        "tool": {
            "importlinter": {
                "root_package": EVERY_HARD,
                "include_external_packages": False,
                "contracts": [
                    {
                        "id": EVERY_HARD,
                        "name": "😀 " + EVERY_HARD,
                        "type": "protected",
                        "protected_modules": [EVERY_HARD, "é", ""],
                        "allowed_importers": [],
                        "as_packages": True,
                    }
                ],
            }
        }
    }
    assert tomllib.loads(_toml(config)) == config


def test_an_astral_char_in_a_contract_name_passes_edge_rules(make_target, capsys) -> None:
    """It was exit 1: "Escaped character is not a Unicode scalar value"."""
    root = make_target()
    edges = root / EDGES
    text = edges.read_text(encoding="utf-8")
    edges.write_text(text.replace('name = "', 'name = "😀 ', 1), encoding="utf-8")
    code, out = _check(root, "edge-rules", capsys)
    assert code == 0, out


# The combined review of v0.4.0..90b9687, C1 = C2 reopened (T2-D56): no summary, no verdict.

NO_SUMMARY = "lint-imports gave no contracts summary, so no verdict. It printed:"
# Review 1 of plumb #8, P4 (T2-D57): one possible cause, after lint-imports' whole output.
POSSIBLE_SHADOWING = (
    "If that doesn't say what to fix, one possible cause: the python-path folder holds a module "
    "named like a standard-library module or a lint-imports dependency, and lint-imports loaded "
    "it in place of its own. Rename it."
)


def test_a_lint_imports_crash_is_a_refusal_not_a_broken_contract(make_target, capsys) -> None:
    """`src/typing_extensions.py` shadows lint-imports' own dependency: it crashed with exit 1
    and a traceback, which plumb reported as a broken contract (exit 1)."""
    root = make_target()
    (root / "src/typing_extensions.py").write_text("x = 1\n")
    code, out = _check(root, "composition-rules", capsys)
    assert code == 2, out
    assert f"{NO_SUMMARY}\n" in out, out
    # lint-imports' whole output, each line indented; its error names the shadowing file.
    assert re.search(r"\n  cannot import name .* from 'typing_extensions'", out), out
    assert re.search(r"\n  .*src/typing_extensions\.py", out), out
    assert out.rstrip().endswith(f"\n{POSSIBLE_SHADOWING}"), out


def test_a_stdlib_named_module_beside_the_package_is_checked(make_target, capsys) -> None:
    """`src/enum.py`: PYTHONPATH="." put it before the stdlib (exit 1); cwd alone does not."""
    root = make_target()
    (root / "src/enum.py").write_text("x = 1\n")
    code, out = _check(root, "composition-rules", capsys)
    assert code == 0, out
    assert "Contracts: 6 kept, 0 broken." in out, out


def test_lint_imports_does_not_inherit_the_caller_s_pythonpath(
    make_target, tmp_path: Path, monkeypatch, capsys
) -> None:
    """Review 1 of plumb #8, P1 (T2-D57): a caller's PYTHONPATH reached lint-imports, so a
    `typing_extensions.py` on it crashed lint-imports (exit 2, no summary). plumb runs in this
    process, so setting the variable here changes only the subprocess's environment."""
    root = make_target()
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / "typing_extensions.py").write_text("x = 1\n")
    monkeypatch.setenv("PYTHONPATH", str(shadow))
    code, out = _check(root, "composition-rules", capsys)
    assert code == 0, out
    assert "Contracts: 6 kept, 0 broken." in out, out


def test_a_broken_contract_is_still_a_finding(make_target, capsys) -> None:
    root = make_target()
    engine = root / "src/sandbox/engines/pricing/engine.py"
    engine.write_text(engine.read_text() + "import sandbox.access.orders.contract\n")
    code, out = _check(root, "edge-rules", capsys)
    assert code == 1, out
    assert "Contracts: 8 kept, 1 broken." in out, out


def test_the_summary_check_reads_the_pinned_lint_imports_output(make_target, lint: Lint) -> None:
    """Real output of the pinned lint-imports, kept and broken: a format change in a future pin
    turns this red."""
    from plumb.imports import lint_access

    root = make_target()
    kept = lint(root, COMPOSITION)
    assert kept.returncode == 0, kept.stdout + kept.stderr
    assert lint_access._summarised(kept.stdout + kept.stderr)
    engine = root / "src/sandbox/engines/pricing/engine.py"
    engine.write_text(engine.read_text() + "import sandbox.access.orders.contract\n")
    broken = lint(root, EDGES)
    assert broken.returncode == 1, broken.stdout + broken.stderr
    assert lint_access._summarised(broken.stdout + broken.stderr)
    assert not lint_access._summarised("Traceback (most recent call last):\nImportError: x\n")


def test_exit_0_with_no_summary_is_a_refusal(make_target, monkeypatch) -> None:
    from plumb.imports import lint_access
    from plumb.inputs.contracts import PlumbError

    root = make_target()
    access = lint_access.LintAccess(root, "src")
    config = access.read(COMPOSITION)
    done = subprocess.CompletedProcess([], 0, stdout="\nsomething else\n\n", stderr="")
    monkeypatch.setattr(lint_access.subprocess, "run", lambda *a, **k: done)
    with pytest.raises(PlumbError) as raised:
        access.run(config)
    assert str(raised.value) == f"{NO_SUMMARY}\n  something else\n{POSSIBLE_SHADOWING}"


def test_no_output_and_no_summary_is_a_refusal(make_target, monkeypatch) -> None:
    from plumb.inputs.contracts import PlumbError

    with pytest.raises(PlumbError) as raised:
        _mocked_run(make_target, monkeypatch, 1, "\n")
    assert str(raised.value) == f"{NO_SUMMARY}\n  (no output)\n{POSSIBLE_SHADOWING}"


def _contract_option(root: Path, old: str, new: str) -> None:
    """Edits the composition config's first contract, "No calls up (...)", a layers contract."""
    config = root / COMPOSITION
    text = config.read_text(encoding="utf-8")
    assert text.count(old) >= 1, text
    config.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_a_contract_option_lint_imports_can_t_parse_is_printed_whole(make_target, capsys) -> None:
    """P4: only the last line was quoted, `exhaustive: Could not parse a boolean from 'maybe'.`,
    which names no contract, and the shadowing hint read as the diagnosis."""
    root = make_target()
    _contract_option(root, "exhaustive = true", 'exhaustive = "maybe"')
    code, out = _check(root, "composition-rules", capsys)
    assert code == 2, out
    assert f"{NO_SUMMARY}\n" in out, out
    assert re.search(r'\n  Contract "No calls up \(.*is not configured correctly:', out), out
    assert "exhaustive: Could not parse a boolean from 'maybe'." in out, out
    assert out.rstrip().endswith(f"\n{POSSIBLE_SHADOWING}"), out


def test_an_unknown_contract_type_is_printed_whole(make_target, capsys) -> None:
    """P4: `Its last line: nosuch` said nothing a user could act on."""
    root = make_target()
    _contract_option(root, 'type = "layers"', 'type = "nosuch"')
    code, out = _check(root, "composition-rules", capsys)
    assert code == 2, out
    assert f"{NO_SUMMARY}\n" in out, out
    # After lint-imports' banner, its one line of its own.
    assert f"\n  nosuch\n{POSSIBLE_SHADOWING}" in out, out


def test_the_docs_name_the_ambiguous_module_and_the_no_summary_refusal(capsys) -> None:
    """P8: action.yml listed three refusals, and the help said exit 2 came only from
    `plumb imports`."""
    with pytest.raises(SystemExit):
        main(["check", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "refuse (exit 2) a lint-imports run that prints no contracts summary" in help_text, (
        help_text
    )
    root = Path(__file__).resolve().parents[1]
    action = " ".join((root / "action.yml").read_text(encoding="utf-8").split())
    assert (
        "an unread file, an unplaced module, an unlisted module or an ambiguous module. Both also "
        "refuse (exit 2) a lint-imports run that prints no contracts summary, since its exit code "
        "is then no verdict."
    ) in action, action
    readme = " ".join((root / "README.md").read_text(encoding="utf-8").split())
    assert (
        "- **Ambiguous module** (a refusal): a module name that two or more files in plumb's "
        "listing of the target's package give"
    ) in readme
    assert "`plumb check` refuses (exit 2) and prints lint-imports' output." in readme


# Review 1 of plumb #8, P2 (T2-D57): the summary's broken count is the verdict; an exit code
# that disagrees with it is a refusal.


def _mocked_run(make_target, monkeypatch, code: int, stdout: str):
    from plumb.imports import lint_access

    root = make_target()
    access = lint_access.LintAccess(root, "src")
    config = access.read(COMPOSITION)
    done = subprocess.CompletedProcess([], code, stdout=stdout, stderr="")
    monkeypatch.setattr(lint_access.subprocess, "run", lambda *a, **k: done)
    return access.run(config)


@pytest.mark.parametrize(
    ("code", "summary"),
    [(1, "Contracts: 6 kept, 0 broken."), (0, "Contracts: 5 kept, 1 broken.")],
)
def test_an_exit_code_that_disagrees_with_the_summary_is_a_refusal(
    make_target, monkeypatch, code: int, summary: str
) -> None:
    from plumb.inputs.contracts import PlumbError

    with pytest.raises(PlumbError) as raised:
        _mocked_run(make_target, monkeypatch, code, f"x\n{summary}\n\nlast words\n")
    assert str(raised.value) == (
        f"lint-imports' exit code ({code}) and its summary disagree, so no verdict. "
        f"Its summary: {summary} Its last line: last words"
    )


@pytest.mark.parametrize(
    ("code", "summary", "verdict"),
    [(1, "Contracts: 5 kept, 1 broken.", 1), (0, "Contracts: 6 kept, 0 broken.", 0)],
)
def test_the_verdict_is_the_summary_s_broken_count(
    make_target, monkeypatch, code: int, summary: str, verdict: int
) -> None:
    run = _mocked_run(make_target, monkeypatch, code, f"x\n{summary}\n")
    assert run.code == verdict
