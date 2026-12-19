"""Reads the target's package as files, parse trees and grimp's import graph, and finds the file
in the repository that a dotted import name names (T2-D43). It never imports the target's code
and reads nothing about what the target installs.
"""

import ast
import importlib
import sys
from pathlib import Path

import grimp

from plumb.imports.contracts import NamedFile, Source, SourceFile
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
            # grimp asks the import system, which returns the loaded module: plumb's own copy.
            raise PlumbError(f"{root_package}: plumb has a module of that name loaded; rename it")
        files = tuple(
            self._file(f) for f in sorted(package_dir.rglob("*.py")) if "__pycache__" not in f.parts
        )
        return Source(self._rel(package_dir), files, self._graph(root_package))

    def in_repo(self, names: frozenset[str]) -> dict[str, NamedFile]:
        """Each dotted name that names a file in the repository, with that file.

        The places searched are the python path, then the repo root, which pytest and `python -m`
        put on the path. What Python would load at run time does not count (T2-D43).
        """
        found = {}
        for name in sorted(names):
            for base in dict.fromkeys((self._path, self._root.resolve())):
                hit = _resolve(base, name)
                if hit:
                    path, bare = hit
                    found[name] = NamedFile(
                        self._rel(path),
                        ".".join(name.split(".")[: len(bare.relative_to(base).parts)])
                        if bare
                        else "",
                        self._rel(bare) if bare else "",
                    )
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


def _resolve(base: Path, name: str) -> tuple[Path, Path | None] | None:
    """The file `name` names from `base`, and the first folder with no `__init__.py` it crossed.

    An import names a file when the walk, folder by folder (with or without `__init__.py`),
    reaches `name.py`, or a folder's `__init__.py`, at any segment; the deepest such file is the
    one it names. A name that ends at a folder with no `__init__.py` names no file (T2-D43).
    """
    folder, bare, named = base, None, None
    for segment in name.split("."):
        module = folder / f"{segment}.py"
        if module.is_file():
            return module, bare
        folder = folder / segment
        if not folder.is_dir():
            break
        init = folder / "__init__.py"
        if init.is_file():
            named = (init, bare)
        elif bare is None:
            bare = folder
    return named
