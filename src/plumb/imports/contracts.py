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
class Site:
    path: str
    line: int
    name: str  # the imported name, or the dynamic-import callable
    resolves_to: str = ""  # an escaping import's file in the repository


@dataclass(frozen=True, slots=True)
class ImportsReport:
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
