"""DTOs and errors for the inputs both subsystems read: the service layout and design documents."""

from collections.abc import Iterable
from dataclasses import dataclass

LAYERS = ("Client", "Manager", "Engine", "ResourceAccess", "Utility")

LAYOUT_FILE = "service-layout.toml"
DESIGN_DIR = "docs/design"


class PlumbError(Exception):
    """An input plumb can't use. The message says what to fix and where."""


# Service layout (T2-D3): target-owned; places each service at its repo path.


@dataclass(frozen=True, slots=True)
class LayoutService:
    name: str
    layer: str
    package: str
    contract: str | None  # a Client has no contract module
    bindings: dict[str, str]  # contract -> class in the contract module (T2-D20 (1))


@dataclass(frozen=True, slots=True)
class ReasonedPackage:
    """A package the layout names with its reason: the composition root, or an exemption."""

    name: str
    package: str
    reason: str


@dataclass(frozen=True, slots=True)
class ServiceLayout:
    root_package: str
    layer_packages: dict[str, str]  # layer -> layer package
    composition_root: ReasonedPackage
    services: tuple[LayoutService, ...]  # in file order
    exemptions: tuple[ReasonedPackage, ...]  # never the composition root

    def service(self, name: str) -> LayoutService | None:
        return next((s for s in self.services if s.name == name), None)


# Design document (wayfinder-design/2): only what plumb reads.


@dataclass(frozen=True, slots=True)
class Call:
    callee: str
    queued: bool


@dataclass(frozen=True, slots=True)
class ServiceRow:
    service: str
    layer: str
    calls: tuple[Call, ...] | None  # None: a referenced row (not a declaration)


@dataclass(frozen=True, slots=True)
class ContractRow:
    """A Contracts row. A blank Input or Output is ""."""

    service: str
    contract: str
    operation: str
    input: str
    output: str


@dataclass(frozen=True, slots=True)
class DesignDocument:
    path: str
    map: str
    status: str  # cleared | revising
    services: tuple[ServiceRow, ...]  # declaring and referenced rows
    contracts: tuple[ContractRow, ...]  # in document order; () if no Contracts section
    depends_on_maps: frozenset[str]  # maps named in cross-map `Depends on`


def declared_services(documents: Iterable[DesignDocument]) -> frozenset[str]:
    """Every service with a declaring row in a cleared or revising document (T2-D22 (10)).

    The one rule for what is declared: `plumb config` and `plumb conformance` both call it, so
    the two checks agree. A revising document's body on disk is its last cleared revision.
    """
    return frozenset(row.service for d in documents for row in d.services if row.calls is not None)


def documents_with_contracts(documents: Iterable[DesignDocument], service: str) -> tuple[str, ...]:
    """The paths of the cleared or revising documents with Contracts rows for a service, sorted
    (T2-D33). It doesn't say which is the latest.
    """
    return tuple(
        sorted({d.path for d in documents if any(row.service == service for row in d.contracts)})
    )
