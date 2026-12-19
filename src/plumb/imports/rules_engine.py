"""The import-direction step's own rules (T2-D36). The composition and edge rules are true only if
what they assume holds; these rules check it, on the same graph lint-imports reads.

An unread file and an unplaced package are refusals: the rules can't evaluate the tree. An
escaping import and a dynamic import are forbidden imports, which no exemption allows.
"""

import ast
from collections.abc import Iterable, Iterator

from plumb.imports.contracts import ImportsReport, NamedFile, Site, Source, SourceFile
from plumb.inputs.contracts import ServiceLayout, place_packages

# The named forms of a dynamic import (Juval Q2, 3: `getattr(importlib, name)` gets past them).
DYNAMIC = frozenset(
    {
        "__import__",
        "builtins.__import__",
        "importlib.__import__",
        "importlib.import_module",
        "importlib.util.spec_from_file_location",
        "importlib.util.spec_from_loader",
        "importlib.util.module_from_spec",
        "importlib.util.LazyLoader",
    }
)


class ImportRulesEngine:
    def candidate_names(self, source: Source) -> frozenset[str]:
        """Every dotted name an absolute import in the package could name a file by."""
        return frozenset(
            name for f in source.files for _, names in _absolute(f.tree) for name in names
        )

    def report(
        self, layout: ServiceLayout, source: Source, in_repo: dict[str, NamedFile]
    ) -> ImportsReport:
        root = layout.root_package
        return ImportsReport(
            package_dir=source.package_dir,
            unread_files=tuple(
                f.path for f in source.files if f.module not in source.graph_modules
            ),
            unplaced_packages=place_packages(layout, source.graph_modules).unplaced,
            escaping_imports=tuple(_escaping(source.files, root, in_repo)),
            dynamic_imports=tuple(s for f in source.files for s in _dynamic(f)),
        )


def _absolute(tree: ast.Module) -> Iterator[tuple[int, tuple[str, ...]]]:
    """Each absolute import, with the names to try in order: for `from a.b import c`, `a.b.c`
    then `a.b` (T2-D43)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, (a.name,)) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            members = tuple(f"{node.module}.{a.name}" for a in node.names if a.name != "*")
            yield node.lineno, (*members, node.module)


def _escaping(
    files: Iterable[SourceFile], root: str, in_repo: dict[str, NamedFile]
) -> Iterator[Site]:
    for f in files:
        for line, names in sorted(_absolute(f.tree)):
            if names[-1].split(".")[0] == root:
                continue
            hit = next((n for n in names if n in in_repo), None)
            if hit:
                yield Site(f.path, line, names[-1], in_repo[hit])


def _dynamic(f: SourceFile) -> Iterator[Site]:
    """Each reference to a named dynamic-import callable, through any import alias."""
    bound = {"__import__": "__import__"}
    for node in ast.walk(f.tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    bound[a.asname] = a.name
                else:
                    top = a.name.split(".")[0]
                    bound[top] = top
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for a in node.names:
                bound[a.asname or a.name] = f"{node.module}.{a.name}"
    sites = set()
    for node in ast.walk(f.tree):
        if isinstance(node, ast.Name | ast.Attribute) and isinstance(node.ctx, ast.Load):
            name = _qualified(node, bound)
            if name in DYNAMIC:
                sites.add(Site(f.path, node.lineno, name))
    return iter(sorted(sites, key=lambda s: (s.line, s.name)))


def _qualified(node: ast.expr, bound: dict[str, str]) -> str | None:
    if isinstance(node, ast.Name):
        return bound.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _qualified(node.value, bound)
        return f"{base}.{node.attr}" if base else None
    return None
