"""DTOs and errors shared by the config subsystem's layers."""

from dataclasses import dataclass

LAYERS = ("Client", "Manager", "Engine", "ResourceAccess", "Utility")

LAYOUT_FILE = "service-layout.toml"
DESIGN_DIR = "docs/design"
COMPOSITION_FILE = "importlinter.composition.toml"
EDGES_FILE = "importlinter.edges.toml"


class PlumbError(Exception):
    """An input plumb can't generate from. The message says what to fix and where."""


# Service layout (T2-D3): target-owned; places each service at its repo path.


@dataclass(frozen=True, slots=True)
class LayoutService:
    name: str
    layer: str
    package: str
    contract: str | None  # a Client has no contract module


@dataclass(frozen=True, slots=True)
class Exemption:
    name: str
    package: str
    reason: str


@dataclass(frozen=True, slots=True)
class ServiceLayout:
    root_package: str
    layer_packages: dict[str, str]  # layer -> container package
    composition_root: Exemption
    services: tuple[LayoutService, ...]  # in file order
    exemptions: tuple[Exemption, ...]  # other than the composition root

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
class DesignDocument:
    path: str
    map: str
    status: str  # cleared | revising
    services: tuple[ServiceRow, ...]  # declaring and referenced rows
    depends_on_maps: frozenset[str]  # maps named in cross-map `Depends on`


# Declarations and rules.


@dataclass(frozen=True, slots=True)
class Declaration:
    """A service's latest declaration: the `Calls` of its declaring row (DB-D22)."""

    service: str
    calls: tuple[Call, ...]
    source: str  # the document path it came from


@dataclass(frozen=True, slots=True)
class Declarations:
    declared: dict[str, Declaration]  # from cleared documents
    revising: frozenset[str]  # declared in a revising document: keep committed rules


@dataclass(frozen=True, slots=True)
class ConfigText:
    composition: str
    edges: str


@dataclass(frozen=True, slots=True)
class StaleFile:
    path: str
    diff: str


@dataclass(frozen=True, slots=True)
class CheckReport:
    stale: tuple[StaleFile, ...]

    @property
    def ok(self) -> bool:
        return not self.stale
