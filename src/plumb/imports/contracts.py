"""DTOs for the import-direction step's own rules (T2-D36, T2-D39)."""

import ast
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SourceFile:
    path: str  # from the target repo root, `/`-separated
    module: str  # the module name its place under the python path gives it
    tree: ast.Module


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
class Site:
    path: str
    line: int
    name: str  # the imported name, or the dynamic-import callable
    names: NamedFile | None = None  # an escaping import's file in the repository


@dataclass(frozen=True, slots=True)
class ImportsReport:
    package_dir: str  # the target's package, from the repo root
    unread_files: tuple[str, ...]  # refusal
    unplaced_packages: tuple[str, ...]  # refusal
    escaping_imports: tuple[Site, ...]  # finding: a forbidden import
    dynamic_imports: tuple[Site, ...]  # finding: a forbidden import

    @property
    def refused(self) -> bool:
        return bool(self.unread_files or self.unplaced_packages)

    @property
    def ok(self) -> bool:
        return not (self.refused or self.escaping_imports or self.dynamic_imports)


@dataclass(frozen=True, slots=True)
class LintRun:
    code: int
    output: str


@dataclass(frozen=True, slots=True)
class Skipped:
    """A contract whose protected module is absent: not checked, not a finding (T2-D47)."""

    contract: str  # its id
    module: str  # the absent protected module


@dataclass(frozen=True, slots=True)
class RulesReport:
    """`plumb check`'s lint-imports run on the composition or edge rules."""

    not_checked: tuple[Skipped, ...]
    lint: LintRun
