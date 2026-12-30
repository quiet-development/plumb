"""The import-direction step's own rules (T2-D36). The composition and edge rules are true only if
what they assume holds; these rules check it, on the same graph lint-imports reads.

An unread file, an unplaced module, an unlisted module and an ambiguous module are refusals: the
rules can't evaluate the tree. An escaping import and a dynamic import are forbidden imports,
which no exemption allows.
"""

import ast
from collections.abc import Iterable, Iterator

from plumb.imports.contracts import ImportsReport, Site, Skipped
from plumb.inputs.contracts import NamedFile, ServiceLayout, Source, SourceFile, refusals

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
        "importlib.machinery.SourceFileLoader",
        "importlib.machinery.SourcelessFileLoader",
        "importlib.machinery.ExtensionFileLoader",
        "runpy.run_module",
        "runpy.run_path",
        "pkgutil.resolve_name",
        "zipimport.zipimporter",
    }
)


class ImportRulesEngine:
    def candidate_names(self, source: Source) -> frozenset[str]:
        """Every dotted name an absolute import in the package could name a file by."""
        return frozenset(name for f in source.files for _, names in _absolute(f) for name in names)

    def report(
        self,
        layout: ServiceLayout,
        source: Source,
        in_repo: dict[str, NamedFile],
        *,
        findings: bool = True,
    ) -> ImportsReport:
        """With `findings=False`, the refusals only, on a source read without parsing."""
        root = layout.root_package
        return ImportsReport(
            package_dir=source.package_dir,
            refusals=refusals(layout, source),
            escaping_imports=tuple(_escaping(source.files, root, in_repo)) if findings else (),
            dynamic_imports=tuple(s for f in source.files for s in _dynamic(f)) if findings else (),
        )

    def runnable(
        self, config: dict, layout: ServiceLayout, modules: frozenset[str]
    ) -> tuple[dict, tuple[Skipped, ...], tuple[str, ...]]:
        """The config lint-imports can evaluate on this tree (T2-D47), the contracts not checked,
        and the modules it can't evaluate (a refusal).

        lint-imports gets only modules in the graph. A missing module in a layout service
        package that is not built (a service declared before its package exists) is dropped:
        as an allowed importer it imports nothing, and a contract left with no protected module
        is not checked, since nothing can import a module that doesn't exist. Any other missing
        module, such as a misnamed composition root, exemption or contract module, is returned
        as input the check can't evaluate (T2-D50).
        """
        unbuilt = [s.package for s in layout.services if not s.built(modules)]
        settings = config.get("tool", {}).get("importlinter", {})
        kept, skipped, missing = [], [], []

        def present(names: list[str]) -> list[str]:
            return [m for m in names if "*" in m or m in modules]

        for contract in settings.get("contracts", []):
            contract = dict(contract)
            if "allowed_importers" in contract:
                importers = contract["allowed_importers"]
                contract["allowed_importers"] = present(importers)
                missing += [
                    m
                    for m in importers
                    if m not in contract["allowed_importers"] and not _in_any(m, unbuilt)
                ]
            if "protected_modules" in contract:
                protected = contract["protected_modules"]
                unbuilt_here = [m for m in protected if _in_any(m, unbuilt)]
                found = present(protected)
                missing += [m for m in protected if m not in found and m not in unbuilt_here]
                contract["protected_modules"] = [m for m in protected if m not in unbuilt_here]
                if unbuilt_here and not contract["protected_modules"]:
                    skipped.append(Skipped(contract.get("id", ""), unbuilt_here[0]))
                    continue
            for field in ("source_modules", "forbidden_modules", "modules", "containers"):
                names = contract.get(field, [])
                missing += [m for m in names if m not in present(names)]
            layers = _layer_modules(contract)
            missing += [m for m in layers if m not in present(layers)]
            kept.append(contract)
        runnable = {"tool": {"importlinter": {**settings, "contracts": kept}}}
        return runnable, tuple(skipped), tuple(dict.fromkeys(missing))


def _layer_modules(contract: dict) -> list[str]:
    """Each required layer's module: `container.layer`, or the layer itself with no container.
    A layer in parentheses is optional in import-linter, so its absence is no input error."""
    layers = [
        name.strip()
        for entry in contract.get("layers", [])
        for name in entry.replace(":", "|").split("|")
        if name.strip() and not name.strip().startswith("(")
    ]
    containers = contract.get("containers", [])
    return [f"{c}.{n}" for c in containers for n in layers] if containers else layers


def _in_any(module: str, packages: list[str]) -> bool:
    return any(_under_module(module, p) for p in packages)


def _under_module(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


def _absolute(f: SourceFile) -> Iterator[tuple[int, tuple[str, ...]]]:
    """Each import as absolute names, with the names to try in order: for `from a.b import c`,
    `a.b.c` then `a.b` (T2-D43). A relative import is resolved against the file's module, as
    Python does: under a dotted root it can climb into a namespace sibling. One that climbs
    above the top-level package fails at import time, so it names nothing."""
    assert f.tree is not None, "read with parse=True for the findings"
    for node in ast.walk(f.tree):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, (a.name,)) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _from_base(f, node)
            if base:
                members = tuple(f"{base}.{a.name}" for a in node.names if a.name != "*")
                yield node.lineno, (*members, base)


def _from_base(f: SourceFile, node: ast.ImportFrom) -> str | None:
    """The absolute module a `from` import reads from, or None if it can't be resolved."""
    if node.level == 0:
        return node.module
    is_package = f.path == "__init__.py" or f.path.endswith("/__init__.py")
    parts = f.module.split(".") if is_package else f.module.split(".")[:-1]
    if node.level - 1 >= len(parts):
        return None
    base = ".".join(parts[: len(parts) - (node.level - 1)])
    return f"{base}.{node.module}" if node.module else base


def _escaping(
    files: Iterable[SourceFile], root: str, in_repo: dict[str, NamedFile]
) -> Iterator[Site]:
    """Each import whose name names a repository file by a name lint-imports doesn't read.

    An escaping-import message quotes the shortest name that names the file: the `from` base
    when it names the same file as the member, otherwise the member (T2-D57, P5)."""
    for f in files:
        for line, names in sorted(_absolute(f)):
            if _under_module(names[-1], root):
                continue
            # T2-D43 as restated (2026-12-21): a name outside the root package that names any
            # file in the repository, inside the target's package or not. lint-imports reads
            # only names under the root; `src.sandbox.x` loads the same file under another one.
            named = (n for n in names if not _under_module(n, root) and n in in_repo)
            hit = next(named, None)
            if hit:
                base = in_repo.get(names[-1])
                label = names[-1] if base and base.path == in_repo[hit].path else hit
                yield Site(f.path, line, label, in_repo[hit])


def _dynamic(f: SourceFile) -> Iterator[Site]:
    """Each reference to a named dynamic-import callable, through any import alias."""
    assert f.tree is not None, "read with parse=True for the findings"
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
