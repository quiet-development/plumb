"""DTOs and errors for the inputs both subsystems read: the service layout and design documents."""

import ast
import keyword
from collections import defaultdict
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

    def built(self, modules: Iterable[str]) -> bool:
        """Whether the service's package is in the graph. The one test of "not built" (a service
        declared before its package exists, T2-D47): `plumb check` and conformance both ask it."""
        return self.package in modules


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
    # Its `Introduced in` names a withdrawn increment and no live increment touches it: the
    # document can't tell whether the service was delivered (DESIGN-FORMAT, T2-D16).
    stranded: bool = False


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


@dataclass(frozen=True, slots=True)
class Partition:
    """Every module under a layer package, in T2-D22 (9)'s groups, each sorted."""

    services: tuple[str, ...]  # layout service packages (not scanned below)
    exemptions: tuple[str, ...]  # exemption packages and the composition root (not scanned below)
    grouping: tuple[str, ...]  # proper ancestors of a placed package (scanned below)
    unplaced: tuple[str, ...]  # anything else: an unplaced module (T2-D39)


def place_packages(layout: ServiceLayout, modules: Iterable[str]) -> Partition:
    """The one partition of the code under each layer package (T2-D22 (9), T2-D36 (2)).

    The import-direction check and the conformance check both refuse a tree with any
    (`refusals()`). Grouping is derived from the layout, never declared in it: a
    proper ancestor of any package the layout places, a service, an exemption or the
    composition root (T2-D22 (9) as amended 2026-12-21).
    """
    modules = frozenset(modules)
    services = {s.package for s in layout.services}
    # Only `plumb config` checks that the composition root sits directly under the root package,
    # so the scan can meet it under a layer package; it is never reported.
    exempt = {e.package for e in (layout.composition_root, *layout.exemptions)}
    groups: dict[str, list[str]] = {"s": [], "e": [], "g": [], "u": []}
    stack = sorted(set(layout.layer_packages.values()))
    while stack:
        parent = stack.pop()
        for module in (m for m in modules if m.rpartition(".")[0] == parent):
            if module in exempt:
                groups["e"].append(module)
            elif module in services:
                groups["s"].append(module)
            elif any(p.startswith(module + ".") for p in services | exempt):
                groups["g"].append(module)
                stack.append(module)
            else:
                groups["u"].append(module)
    return Partition(*(tuple(sorted(groups[k])) for k in "segu"))


# The target's package as files (T2-D36): read once, by the one reading step both the
# import-direction check and the conformance check call (Juval, 2026-12-21).


@dataclass(frozen=True, slots=True)
class SourceFile:
    path: str  # from the target repo root, `/`-separated
    module: str  # the module name its place under the python path gives it
    tree: ast.Module | None  # None when read for the refusals only, which need no parse


@dataclass(frozen=True, slots=True)
class Source:
    """The target's package as files and as grimp's import graph."""

    package_dir: str  # from the target repo root
    files: tuple[SourceFile, ...]
    graph_modules: frozenset[str]


@dataclass(frozen=True, slots=True)
class NamedFile:
    """The repository file a dotted name names (T2-D43), from the repo root."""

    path: str
    bare_name: str = ""  # the name's part that reached the first folder with no `__init__.py`
    bare_folder: str = ""  # that folder, from the repo root; "" if the walk crossed none
    module: str = ""  # the file's name read from the python-path folder; "" if outside it


@dataclass(frozen=True, slots=True)
class UnreadFile:
    path: str  # from the target repo root
    # The first path segment below the package folder (a folder, or the file name less `.py`)
    # that no import can name: not a Python identifier, or a keyword. A file whose stem is empty
    # gives its file name (`.py`). None if every segment is nameable.
    unnameable: str | None


@dataclass(frozen=True, slots=True)
class AmbiguousModule:
    module: str
    paths: tuple[str, ...]  # every listed file that gives the name, sorted; two or more


@dataclass(frozen=True, slots=True)
class Refusals:
    """What makes a tree one no rule can evaluate (T2-D36, T2-D39): a refusal, exit 2."""

    unread_files: tuple[UnreadFile, ...]  # a `.py` file under the package not in the graph
    unplaced_modules: tuple[str, ...]  # `place_packages`' fourth group
    unlisted_modules: tuple[str, ...]  # a graph module plumb's listing has no file for
    ambiguous_modules: tuple[AmbiguousModule, ...]  # a module name two or more listed files give

    def __bool__(self) -> bool:
        return bool(
            self.unread_files
            or self.unplaced_modules
            or self.unlisted_modules
            or self.ambiguous_modules
        )

    def lines(self) -> list[str]:
        return (
            [
                f"unread file {f.path}: not a module in the import graph, so no rule reads it. "
                + _unread_remedy(f.unnameable)
                for f in self.unread_files
            ]
            + [
                f"unplaced module {module}: {LAYOUT_FILE} places it as no service, exemption "
                "or grouping package. If it is a service, add its entry; if it is shared on "
                "purpose, add an [exemptions] entry with its reason; otherwise move it into "
                "a service's package"
                for module in self.unplaced_modules
            ]
            + [
                f"unlisted module {module}: in the import graph, but plumb lists no file for it, "
                "so plumb's rules don't read it. A linked folder under the root package is the "
                "usual cause: make it a real folder"
                for module in self.unlisted_modules
            ]
            + [
                f"ambiguous module {a.module}: {_joined(a.paths)} give this name, and a module "
                "name names one file, so no rule reads the others' imports: rename all but one"
                for a in self.ambiguous_modules
            ]
        )


def _unread_remedy(segment: str | None) -> str:
    """Each reason is true of its case: a keyword is an identifier (T2-D57, P7)."""
    if segment is None:
        return "Put an __init__.py in every folder under the root package"
    kind = "a Python keyword" if keyword.iskeyword(segment) else "not a Python identifier"
    return (
        f'"{segment}" is {kind}, so no import can name it: '
        "rename it, or move it out of the root package"
    )


def _joined(items: tuple[str, ...]) -> str:
    """`a and b`, `a, b and c`."""
    return f"{', '.join(items[:-1])} and {items[-1]}"


def refusals(layout: ServiceLayout, source: Source) -> Refusals:
    """The one rule for a tree the checks can't evaluate; both checks call it. The file list
    and the graph are compared both ways, so plumb's rules read what lint-imports reads
    (T2-D36, T2-D51): grimp gives no file per module, so the list can't be built from it.
    An unread file's path, not its module, gives the segment no import can name: for
    `some.module.py` it is `some.module` (the eighth review of 066a8c2, F1). The list must
    give each module name to at most one file: the graph has one module per name, so of two
    files that give one name lint-imports reads at most one (T2-D56)."""
    by_module: dict[str, list[str]] = defaultdict(list)
    for f in source.files:
        by_module[f.module].append(f.path)
    listed = set(by_module)
    return Refusals(
        unread_files=tuple(
            UnreadFile(f.path, _unnameable(f.path, source.package_dir))
            for f in source.files
            if f.module not in source.graph_modules
        ),
        unplaced_modules=place_packages(layout, source.graph_modules).unplaced,
        unlisted_modules=tuple(sorted(source.graph_modules - listed)),
        ambiguous_modules=tuple(
            AmbiguousModule(module, tuple(sorted(paths)))
            for module, paths in sorted(by_module.items())
            if len(paths) > 1
        ),
    )


def _unnameable(path: str, package_dir: str) -> str | None:
    """The first segment of `path` below `package_dir` that no import can name: a folder name,
    or the file name less its final `.py`, that is not a Python identifier or is a keyword
    (T2-D57, P7). A file whose stem is empty gives its file name, `.py` (P10). None if every
    segment is nameable."""
    *folders, name = path.removeprefix(f"{package_dir}/").split("/")
    stem = name.removesuffix(".py") or name
    return next((s for s in (*folders, stem) if not s.isidentifier() or keyword.iskeyword(s)), None)
