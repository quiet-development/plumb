"""Reads the target's package as files, parse trees and grimp's import graph, and finds where a
top-level import name resolves in the repository. It never imports the target's code.
"""

import ast
import importlib
import sys
from pathlib import Path

import grimp

from plumb.imports.contracts import Source, SourceFile
from plumb.inputs.contracts import PlumbError


class SourceAccess:
    def __init__(self, root: Path, python_path: str) -> None:
        self._root = root
        self._path = (root / python_path).resolve()

    def read(self, root_package: str) -> Source:
        package_dir = self._path / root_package
        if not package_dir.is_dir():
            raise PlumbError(
                f"{root_package}: no package folder at {self._rel(package_dir)}; set the "
                "python-path input to the folder that holds it (`.` for the repo root)"
            )
        if root_package in sys.modules:
            # find_spec returns the loaded module's spec, so grimp would read plumb's own copy.
            raise PlumbError(f"{root_package}: plumb has a module of that name loaded; rename it")
        files = tuple(
            self._file(f) for f in sorted(package_dir.rglob("*.py")) if "__pycache__" not in f.parts
        )
        return Source(self._rel(package_dir), files, self._graph(root_package))

    def in_repo(self, names: frozenset[str]) -> dict[str, str]:
        """Each top-level name that resolves to a file in the repository, with that file.

        The places searched are the python path and the repo root, which pytest and `python -m`
        put on the path. Only a regular package or a module counts: a folder without `__init__.py`
        is a namespace package, which any installed package of that name wins over, and plumb
        can't see what the target installs.
        """
        found = {}
        for name in sorted(names):
            for base in dict.fromkeys((self._path, self._root.resolve())):
                hit = _resolve(base, name)
                if hit:
                    found[name] = self._rel(hit)
                    break
        return found

    def _file(self, path: Path) -> SourceFile:
        relative = path.relative_to(self._path).with_suffix("")
        parts = relative.parts[:-1] if relative.name == "__init__" else relative.parts
        try:
            tree = ast.parse(path.read_bytes(), filename=str(path))
        except (SyntaxError, ValueError) as exc:
            raise PlumbError(f"{self._rel(path)}: can't parse it: {exc}") from exc
        return SourceFile(self._rel(path), ".".join(parts), tree)

    def _graph(self, root_package: str) -> frozenset[str]:
        sys.path.insert(0, str(self._path))
        importlib.invalidate_caches()
        try:
            graph = grimp.build_graph(root_package, cache_dir=None)
        except Exception as exc:  # grimp raises several types for an unreadable package
            raise PlumbError(
                f"{root_package}: grimp can't read the code at {self._path}: {exc}"
            ) from exc
        finally:
            sys.path.remove(str(self._path))
        return frozenset(graph.modules)

    def _rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self._root.resolve()).as_posix()
        except ValueError:
            raise PlumbError(f"{path} resolves outside the repo root {self._root}") from None


def _resolve(base: Path, name: str) -> Path | None:
    for regular in (base / f"{name}.py", base / name / "__init__.py"):
        if regular.is_file():
            return regular
    return None
