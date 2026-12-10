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
        source = self._source(root_package)
        sys.path.insert(0, str(source))
        importlib.invalidate_caches()
        try:
            graph = grimp.build_graph(root_package, cache_dir=None)
        except Exception as exc:  # grimp raises several types for an unreadable package
            raise PlumbError(
                f"{root_package}: grimp can't read the code at {source}: {exc}"
            ) from exc
        finally:
            sys.path.remove(str(source))
        return CodeGraph(
            modules=frozenset(graph.modules),
            imports={
                m: frozenset(graph.find_modules_directly_imported_by(m)) for m in graph.modules
            },
        )

    def contract_module(self, root_package: str, module: str) -> ContractModule:
        try:
            loaded = griffe.load(
                module, search_paths=[str(self._source(root_package))], allow_inspection=False
            )
        except (ImportError, KeyError, griffe.GriffeError):  # KeyError: no such submodule
            return ContractModule(module=module, found=False, classes={})
        classes = {
            name: _class(obj)
            for name, obj in loaded.members.items()
            if not obj.is_alias and obj.is_class
        }
        return ContractModule(module=module, found=True, classes=classes)

    def _source(self, root_package: str) -> Path:
        src = self._root / "src"
        return src if (src / root_package).is_dir() else self._root


def _class(cls: griffe.Class) -> ClassShape:
    return ClassShape(
        name=cls.name,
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
