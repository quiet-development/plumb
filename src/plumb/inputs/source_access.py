"""Reads the target's package as files, parse trees and grimp's import graph, and finds the file
in the repository that a dotted import name names (T2-D43). It never imports the target's code
and reads nothing about what the target installs.
"""

import ast
import importlib
import os
import sys
from pathlib import Path

import grimp

from plumb.inputs.contracts import NamedFile, PlumbError, Source, SourceFile


class SourceAccess:
    def __init__(self, root: Path, python_path: str, *, remedy: str) -> None:
        """`python_path` is one folder, relative to `root` or absolute; the CLI refuses a
        `--python-path` that lists more than one. `remedy` ends the refusal when the root
        package is not there: each caller chose the folder its own way (review 7, F8)."""
        self._root = root
        self._python_path = python_path
        self._path = (root / python_path).resolve()
        self._remedy = remedy

    def read(self, root_package: str, *, parse: bool) -> Source:
        """The package's files and grimp's graph. `parse` only for the findings: the refusals
        need paths, module names and the graph, and grimp's own parser reads newer syntax than
        an older `ast` (the fourth review of plumb #7)."""
        # A dotted root (a namespace portion, `company.sandbox`) is a folder per segment.
        package_dir = self._path.joinpath(*root_package.split("."))
        if not package_dir.is_dir():
            raise PlumbError(
                f"{root_package}: no package folder at {self._rel(package_dir)}; {self._remedy}"
            )
        segments = root_package.split(".")
        self._refuse_a_folder_linked_out(segments)
        for depth in range(1, len(segments)):
            init = self._path.joinpath(*segments[:depth], "__init__.py")
            if init.is_file():
                # grimp would import it (running its code) and then refuse: NotATopLevelModule.
                raise PlumbError(
                    f"{root_package}: {'.'.join(segments[:depth])} is a regular package "
                    f"({self._rel(init)}); a dotted root package's parents must be namespace "
                    "folders, with no __init__.py: grimp and lint-imports take no other root"
                )
        # grimp asks the import system, which returns the loaded module: plumb's own copy. A
        # dotted root's parent counts only as a regular package; grimp itself loads the
        # namespace parent, and `plumb check` reads the source twice in one process.
        top = root_package.partition(".")[0]
        if root_package in sys.modules or getattr(sys.modules.get(top), "__file__", None):
            raise PlumbError(f"{top}: plumb has a module of that name loaded; rename it")
        files = tuple(self._file(f, parse) for f in _listed(package_dir))
        return Source(self._shown(package_dir), files, self._graph(root_package))

    def _refuse_a_folder_linked_out(self, segments: list[str]) -> None:
        """The first folder from the python-path folder down to the package folder that links
        outside the repository is a refusal, named as listed (T2-D57, P9). Without it, the first
        file under it was blamed, though that file is real."""
        root = self._root.resolve()
        folders = [self._root / self._python_path]
        folders += [self._path.joinpath(*segments[:d]) for d in range(1, len(segments) + 1)]
        for depth, folder in enumerate(folders):
            if folder.is_symlink() and not _in_repo(folder, root):
                # The python-path folder is named as given; below it, as `_shown` names a file.
                shown = self._shown(folder) if depth else Path(self._python_path).as_posix()
                raise PlumbError(
                    f"{shown}: links outside the repository, and plumb reads only the repository "
                    "tree: make it a real folder"
                )

    def in_repo(self, names: frozenset[str], root_package: str) -> dict[str, NamedFile]:
        """Each dotted name that names a file in the repository, with that file.

        The places searched are the python path, then the repo root, which pytest and `python -m`
        put on the path. What Python would load at run time does not count (T2-D43). A file in
        the package folder, links followed, is shown as listed and named by its module there,
        as `read()` shows it, whatever name reached it (T2-D57, P6).
        """
        package = self._path.joinpath(*root_package.split("."))
        found = {}
        for name in sorted(names):
            for base in dict.fromkeys((self._path, self._root.resolve())):
                hit = _resolve(base, name, self._root.resolve())
                if hit:
                    path, bare = hit
                    listed = _listed_as(path, package)
                    found[name] = NamedFile(
                        self._shown(listed) if listed else self._rel(path),
                        ".".join(name.split(".")[: len(bare.relative_to(base).parts)])
                        if bare
                        else "",
                        self._rel(bare) if bare else "",
                        self._module(listed or path),
                    )
                    break
        return found

    def _module(self, path: Path) -> str:
        """The name a file has read from the python-path folder, or "" if it is outside it. A
        path under the python-path folder as listed is read as listed, links not followed."""
        if path.is_relative_to(self._path):
            parts = path.relative_to(self._path).with_suffix("").parts
        elif path.resolve().is_relative_to(self._path):
            parts = path.resolve().relative_to(self._path).with_suffix("").parts
        else:
            return ""
        return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)

    def _shown(self, path: Path) -> str:
        """A listed file's path as listed, from the repo root: a link is not followed, so it is
        the name its module comes from (the eighth review of 066a8c2, F6)."""
        return (Path(self._rel(self._path)) / path.relative_to(self._path)).as_posix()

    def _file(self, path: Path, parse: bool) -> SourceFile:
        relative = path.relative_to(self._path).with_suffix("")
        parts = relative.parts[:-1] if relative.name == "__init__" else relative.parts
        shown = self._shown(path)
        try:
            data = path.read_bytes()
        except OSError as exc:
            # A broken link, a folder named `*.py`, a file plumb may not read: a refusal, as in
            # the walk's own reads. A link's target may not exist.
            raise PlumbError(f"{shown}: can't read it: {exc.strerror}") from None
        if not _in_repo(path, self._root.resolve()):
            raise PlumbError(
                f"{shown}: links outside the repository, and plumb reads only the repository "
                "tree: make it a real file"
            )
        if not parse:
            return SourceFile(shown, ".".join(parts), None)
        try:
            tree = ast.parse(data, filename=str(path))
        except SyntaxError as exc:
            # The target's Python is a volatility plumb doesn't pin yet (Juval, 2026-12-21): a
            # file valid on a newer Python fails here, though grimp's own parser reads it.
            python = f"{sys.version_info.major}.{sys.version_info.minor}"
            raise PlumbError(
                f"{shown}: can't parse it with Python {python}, the Python plumb runs "
                f"on: {exc}. If the file is valid on the target's Python, that Python is newer: "
                "run plumb on it (`uvx --python <version> --from <plumb> plumb ...`)"
            ) from exc
        except ValueError as exc:
            raise PlumbError(f"{shown}: can't parse it: {exc}") from exc
        return SourceFile(shown, ".".join(parts), tree)

    def _graph(self, root_package: str) -> frozenset[str]:
        sys.path.insert(0, str(self._path))
        importlib.invalidate_caches()
        try:
            graph = grimp.build_graph(root_package, cache_dir=None)
        except Exception as exc:  # grimp raises several types for an unreadable package
            raise PlumbError(
                f"{root_package}: grimp can't read the code at {self._path}: "
                f"{str(exc) or type(exc).__name__}"
            ) from exc
        finally:
            sys.path.remove(str(self._path))
        return frozenset(graph.modules)

    def _rel(self, path: Path) -> str:
        root = self._root.resolve()
        if not _in_repo(path, root):
            raise PlumbError(f"{path} resolves outside the repo root {self._root}")
        return path.resolve().relative_to(root).as_posix()


def _listed_as(path: Path, package: Path) -> Path | None:
    """`path` under the package folder as listed (`package`, links not followed), if it is a
    file in that folder once links are followed; else None."""
    resolved, folder = path.resolve(), package.resolve()
    return package / resolved.relative_to(folder) if resolved.is_relative_to(folder) else None


def _resolve(base: Path, name: str, root: Path) -> tuple[Path, Path | None] | None:
    """The file `name` names from `base`, and the first folder with no `__init__.py` it crossed.

    An import names a file when the walk, folder by folder (with or without `__init__.py`),
    reaches `name.py`, or a folder's `__init__.py`, at any segment; the deepest such file is the
    one it names. A folder is walked before a `name.py` beside it. A name that ends at a folder
    with no `__init__.py`, with no file reached on the way, names no file (T2-D43). Each segment
    must match a folder entry in its own case, as Python's importer requires. An entry that a
    link leads out of the repository is not in it, so the walk stops there. `base` itself (the
    python-path folder or the repo root) must be readable, or it is a refusal; below it, an
    entry plumb can't read names no file (`_entry`).
    """
    _entries(base)
    return _walk(base, name.split("."), None, root)


def _walk(
    folder: Path, segments: list[str], bare: Path | None, root: Path
) -> tuple[Path, Path | None] | None:
    segment, rest = segments[0], segments[1:]
    entries = _listing(folder)
    found = None
    sub = folder / segment
    if _entry(sub, entries, root, Path.is_dir):
        init = sub / "__init__.py"
        has_init = _entry(init, _listing(sub), root, Path.is_file)
        found = _walk(sub, rest, bare or (None if has_init else sub), root) if rest else None
        if found is None and has_init:
            found = init, bare
    module = folder / f"{segment}.py"
    if found is None and _entry(module, entries, root, Path.is_file):
        found = module, bare
    return found


def _entry(path: Path, entries: frozenset[str], root: Path, kind) -> bool:
    """The one test for each step of the walk: the name is a folder entry in its own case, it
    doesn't lead out of the repository or into a link loop, and it is of the kind wanted.

    An entry plumb can't read names no file (T2-D56, C4): a folder `_listing` can't list (it
    has no entries), a path `_is` can't test (a folder that can be listed but not searched),
    and a link loop. The common source is an untracked folder, such as a root-owned docker
    volume or a cache, which CI doesn't have, so CI finds no file either; a refusal made local
    and CI disagree on every run, with no remedy the user could carry out. The trade-off: a
    tracked folder made unreadable locally reads as empty locally, while CI reads it and is
    stricter. CI is the required check, so the gate's verdict is unchanged. The base folder
    (`_resolve`) and the package's own listing (`_listed`) still refuse."""
    if path.name not in entries:
        return False
    try:
        if not _in_repo(path, root):
            return False
    except RuntimeError:  # a link loop: Python can't load it either
        return False
    return _is(path, kind)


def _in_repo(path: Path, root: Path) -> bool:
    """The one test that a path, links followed, is in the repository; `root` is resolved."""
    return path.resolve().is_relative_to(root)


def _listed(package_dir: Path) -> list[Path]:
    """Every `.py` entry under the package, as `rglob("*.py")` gives them (a folder named `*.py`
    included, so `_file` refuses it; links to folders not followed), but a folder plumb can't
    list is a refusal: grimp skips it too, so no rule would read its files (the seventh review
    of plumb #7)."""

    def refuse(exc: OSError) -> None:
        raise PlumbError(f"{exc.filename}: can't read it: {exc.strerror}")

    found = []
    for folder, folders, names in os.walk(package_dir, onerror=refuse):
        folders[:] = [f for f in folders if f != "__pycache__"]
        found += [Path(folder, n) for n in (*folders, *names) if n.endswith(".py")]
    return sorted(found)


def _entries(folder: Path) -> frozenset[str]:
    """The base folder's entries; one plumb can't list is a refusal."""
    try:
        return frozenset(os.listdir(folder))
    except OSError as exc:
        raise PlumbError(f"{folder}: can't read it: {exc.strerror}") from None


def _listing(folder: Path) -> frozenset[str]:
    """A folder's entries in the walk; one plumb can't list has none (`_entry`)."""
    try:
        return frozenset(os.listdir(folder))
    except OSError:
        return frozenset()


def _is(path: Path, test) -> bool:
    """Whether the path is of the kind wanted; one plumb can't test is not (`_entry`)."""
    try:
        return test(path)
    except OSError:
        return False
