"""The service layout's input errors that both checks share: a service package never contains
another, and never sits inside an exemption package (T2-D29)."""

from collections.abc import Callable
from pathlib import Path

import pytest

from plumb.cli import main

# make_target is provided by tests/conftest.py

Target = Callable[..., Path]

CHECKS = {
    "config": ["config", "--check"],
    "conformance": ["conformance", "docs/design/skeleton.md"],
}
# layer -> the target's service in it, and that service's package
OUTER = {
    "Client": ("Console", "sandbox.clients.console"),
    "Manager": ("OrderingManager", "sandbox.managers.ordering"),
    "Engine": ("PricingEngine", "sandbox.engines.pricing"),
    "ResourceAccess": ("OrderAccess", "sandbox.access.orders"),
    "Utility": ("Clock", "sandbox.utilities.clock"),
}


def _service(name: str, layer: str, package: str) -> str:
    contract = "" if layer == "Client" else f'contract = "{package}.contract"\n'
    return f'[services.{name}]\nlayer = "{layer}"\npackage = "{package}"\n{contract}\n'


def _exemption(package: str) -> str:
    return f'[exemptions.shared]\npackage = "{package}"\nreason = "helpers"\n\n'


def _add(root: Path, tables: str, first: bool = False) -> None:
    """Adds tables to the layout, after the others or (`first`) before the target's services."""
    path = root / "service-layout.toml"
    text = path.read_text()
    at = text.index("[services.Console]") if first else len(text)
    path.write_text(f"{text[:at]}\n{tables}{text[at:]}")


def _run(root: Path, check: str) -> int:
    return main([*CHECKS[check], "--root", str(root)])


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("first", [False, True], ids=["inner-last", "inner-first"])
@pytest.mark.parametrize("layer", OUTER)
def test_a_service_package_inside_another_is_an_input_error(
    make_target: Target, capsys: pytest.CaptureFixture[str], layer: str, first: bool, check: str
) -> None:
    root = make_target()
    outer, package = OUTER[layer]
    _add(root, _service("Inner", layer, f"{package}.inner"), first)

    assert _run(root, check) == 2

    assert (
        f"[services.Inner]: {package}.inner is inside {package}, the package of "
        f"[services.{outer}]. Make them peers, or make {package} a grouping package"
    ) in capsys.readouterr().err


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("layer", OUTER)
def test_a_service_package_inside_an_exemption_is_an_input_error(
    make_target: Target, capsys: pytest.CaptureFixture[str], layer: str, check: str
) -> None:
    root = make_target()
    package = f"{OUTER[layer][1].rpartition('.')[0]}.shared"
    _add(root, _service("Inner", layer, f"{package}.inner") + _exemption(package))

    assert _run(root, check) == 2

    assert (
        f"[services.Inner]: {package}.inner is inside {package}, the package of "
        f"[exemptions.shared]. Make them peers, or make {package} a grouping package"
    ) in capsys.readouterr().err


@pytest.mark.parametrize("layer", OUTER)
def test_peers_and_grouped_services_are_accepted(make_target: Target, layer: str) -> None:
    """A name that only starts with another's is a peer; a grouping package is the remedy."""
    root = make_target()
    package = OUTER[layer][1]
    container = package.rpartition(".")[0]
    _add(
        root,
        _service("Peer", layer, f"{package}_two")
        + _service("GroupedA", layer, f"{container}.group.a")
        + _service("GroupedB", layer, f"{container}.group.b")
        + _exemption(f"{container}.gro"),
    )

    assert main(["config", "--root", str(root)]) == 0
    assert _run(root, "config") == 0


def test_built_is_whether_the_package_is_in_the_graph() -> None:
    """One owner of "not built" (T2-D47): `plumb check` and conformance both call it."""
    from plumb.inputs.contracts import LayoutService

    service = LayoutService("RefundsEngine", "Engine", "sandbox.engines.refunds", None, {})
    assert service.built(frozenset({"sandbox", "sandbox.engines.refunds"}))
    assert not service.built(frozenset({"sandbox", "sandbox.engines.refunds.contract"}))
