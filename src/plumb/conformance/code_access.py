"""Reads the target's code statically: imports with grimp, contract modules with griffe.

Neither imports the target's code. The source directory is `src/` if the root package is there,
else the repo root.
"""

import importlib
import sys
from pathlib import Path

import griffe
import grimp

from plumb.conformance.contracts import ClassShape, CodeGraph, ContractModule, MethodShape
from plumb.inputs.contracts import PlumbError

PROTOCOLS = ("typing.Protocol", "typing_extensions.Protocol")


class CodeAccess:
    def __init__(self, root: Path) -> None:
        self._root = root

    def graph(self, root_package: str) -> CodeGraph:
        source = self.folder(root_package)
        sys.path.insert(0, str(source))
        importlib.invalidate_caches()
        try:
            graph = grimp.build_graph(root_package, cache_dir=None)
        except Exception as exc:  # grimp raises several types for an unreadable package
            raise PlumbError(
                f"{root_package}: grimp can't read the code at {source}: "
                f"{str(exc) or type(exc).__name__}"
            ) from exc
        finally:
            sys.path.remove(str(source))
        return CodeGraph(
            modules=frozenset(graph.modules),
            imports={
                m: frozenset(graph.find_modules_directly_imported_by(m)) for m in graph.modules
            },
        )

    def contract_modules(
        self, root_package: str, wanted: dict[str, str]
    ) -> dict[str, ContractModule]:
        """Reads each contract module in `wanted` (contract module -> its service's package).

        One griffe load of the root package serves every module (review fix 7).
        """
        if not wanted:
            return {}
        loader = griffe.GriffeLoader(
            search_paths=[str(self.folder(root_package))], allow_inspection=False
        )
        try:
            loader.load(root_package)
        except (ImportError, griffe.GriffeError):
            return {m: ContractModule(m, False, {}, {}) for m in wanted}
        return {
            m: _contract_module(loader.modules_collection, m, package)
            for m, package in wanted.items()
        }

    def folder(self, root_package: str) -> Path:
        """The folder that holds the root package: `src/` if it is there, else the repo root."""
        src = self._root / "src"
        return src if src.joinpath(*root_package.split(".")).is_dir() else self._root


def _contract_module(
    collection: griffe.ModulesCollection, module: str, package: str
) -> ContractModule:
    try:
        loaded = collection[module]
    except KeyError:  # no such submodule
        return ContractModule(module, False, {}, {})
    classes, outside = {}, {}
    for name, obj in loaded.members.items():
        if not obj.is_alias:
            if obj.is_class:
                classes[name] = _class(obj, name)
            continue
        # T2-D22 (8): a re-export counts only if it resolves inside the service's package.
        try:
            target = obj.final_target
        except griffe.AliasResolutionError:
            if not _inside(obj.target_path, package):
                outside[name] = obj.target_path
            continue  # unresolved inside the package: not found, never guessed
        if not _inside(target.path, package):
            outside[name] = target.path
        elif target.is_class:
            classes[name] = _class(target, name)
    return ContractModule(module, True, classes, outside)


def _inside(path: str, package: str) -> bool:
    return path == package or path.startswith(package + ".")


def _class(cls: griffe.Class, name: str) -> ClassShape:
    return ClassShape(
        name=name,
        is_protocol=any(getattr(b, "canonical_path", str(b)) in PROTOCOLS for b in cls.bases),
        methods=tuple(
            _method(obj)
            for name, obj in cls.members.items()
            if not obj.is_alias and obj.is_function and not name.startswith("_")
        ),
    )


def _method(fn: griffe.Function) -> MethodShape:
    params = [p for p in fn.parameters if p.name not in ("self", "cls")]
    return MethodShape(
        name=fn.name,
        parameters=tuple("" if p.annotation is None else str(p.annotation) for p in params),
        returns="" if fn.returns is None else str(fn.returns),
    )
