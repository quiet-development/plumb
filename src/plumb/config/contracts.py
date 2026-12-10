"""DTOs shared by the config subsystem's layers. Layout and document DTOs are in plumb.inputs."""

from dataclasses import dataclass

from plumb.inputs.contracts import Call

COMPOSITION_FILE = "importlinter.composition.toml"
EDGES_FILE = "importlinter.edges.toml"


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
