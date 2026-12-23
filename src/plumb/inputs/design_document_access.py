"""Reads `wayfinder-design/2` documents in `docs/design/` (T2-D10: version 2 only).

plumb reads only the front matter, Services, Contracts and Increments: a service's declaring rows
and their `Calls`, the Contracts rows (the section is optional), every increment's `Touches` (live
and withdrawn, T2-D11 (1)), and cross-map `Depends on`. It doesn't run design-to-board's checks; it
fails on anything it can't read.
"""

import re
from pathlib import Path

from plumb.inputs.contracts import (
    DESIGN_DIR,
    LAYERS,
    Call,
    ContractRow,
    DesignDocument,
    PlumbError,
    ServiceRow,
)

FORMAT = "wayfinder-design/2"
STATUSES = ("cleared", "revising")
SERVICES_HEADER = ("Service", "Layer", "Encapsulates", "Introduced in", "Calls")
INCREMENTS_HEADER = (
    "ID", "Increment", "Kind", "Pulse", "Touches",
    "Depends on", "Order", "Decided by", "Published",
)  # fmt: skip
CONTRACTS_HEADER = ("Service", "Contract", "Operation", "Input", "Output", "Type pair")
NO_CALLS = "none"
QUEUED = re.compile(r"(.*\S) \(queued\)")
CROSS_MAP = re.compile(r"([a-z0-9][a-z0-9._-]*):I[1-9]\d*")
UNESCAPED_BAR = re.compile(r"(?<!\\)\|")
SEPARATOR = re.compile(r"\|(?:\s*:?-+:?\s*\|)+")
FIX = "revise the map in wayfinder and Publish again"


class DesignDocumentAccess:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._dir = self._root / DESIGN_DIR

    def read_all(self) -> tuple[DesignDocument, ...]:
        if not self._dir.is_dir():
            return ()
        return tuple(self._read(path) for path in sorted(self._dir.glob("*.md")))

    def read(self, document: str) -> DesignDocument:
        """One document, by its path relative to the target root."""
        path = (self._root / document).resolve()
        if not path.is_file() or not path.is_relative_to(self._root):
            raise PlumbError(f"{document}: not a file in the target repo")
        return self._read(path)

    def _read(self, path: Path) -> DesignDocument:
        rel = path.relative_to(self._root).as_posix()
        lines = path.read_text(encoding="utf-8").splitlines()
        front = _front_matter(lines, rel)
        services = _table(lines, "## Services", SERVICES_HEADER, rel)
        increments = _table(lines, "## Increments", INCREMENTS_HEADER, rel)
        contracts = (
            _table(lines, "## Contracts", CONTRACTS_HEADER, rel) if "## Contracts" in lines else []
        )
        touched = {name for row in increments for name in _list(row[4])}
        cross_maps = {
            m.group(1)
            for row in increments
            for dep in _list(row[5])
            if (m := CROSS_MAP.fullmatch(dep))
        }
        # `r1, withdrawn r2`: a withdrawal is the only change to a published row's `Published`.
        withdrawn = {
            row[0] for row in increments if any(p.startswith("withdrawn") for p in _list(row[8]))
        }
        # Stranded (DESIGN-FORMAT): `Introduced in` names a withdrawn row and no live row touches
        # the service. design-to-board's check 9 enforces the second half; plumb runs no checks,
        # so it reads both rather than trust them (the fourth review of plumb #7).
        live_touched = {
            name for row in increments if row[0] not in withdrawn for name in _list(row[4])
        }
        rows = tuple(_service_row(row, touched, withdrawn, live_touched, rel) for row in services)
        named = {row.service for row in rows}
        for name in sorted(touched - named):
            _fail(rel, f"`Touches` names {name}, which has no Services row")
        for row in rows:
            for call in row.calls or ():
                if call.callee not in named:
                    _fail(rel, f"{row.service} calls {call.callee}, which has no Services row")
        for row in contracts:
            if row[0] not in named:
                _fail(rel, f"a Contracts row names {row[0]}, which has no Services row")
        return DesignDocument(
            path=rel,
            map=front["map"],
            status=front["status"],
            services=rows,
            contracts=tuple(ContractRow(*row[:5]) for row in contracts),
            depends_on_maps=frozenset(cross_maps - {front["map"]}),
        )


def _front_matter(lines: list[str], rel: str) -> dict[str, str]:
    if not lines or lines[0].strip() != "---":
        _fail(rel, f"no front matter; plumb reads {FORMAT} documents only")
    try:
        end = lines.index("---", 1)
    except ValueError:
        _fail(rel, "front matter is not closed with ---")
    front = {}
    for line in lines[1:end]:
        key, _, value = line.partition(":")
        front[key.strip()] = value.strip()
    if front.get("format") != FORMAT:
        _fail(rel, f"format is {front.get('format')!r}; plumb reads {FORMAT} only (T2-D10)")
    if front.get("status") not in STATUSES:
        _fail(rel, f"status is {front.get('status')!r}, not one of {', '.join(STATUSES)}")
    if not front.get("map"):
        _fail(rel, "front matter has no `map`")
    return front


def _table(lines: list[str], heading: str, header: tuple[str, ...], rel: str) -> list[tuple]:
    try:
        start = lines.index(heading)
    except ValueError:
        _fail(rel, f"no `{heading}` section")
    body = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if line.startswith("|"):
            body.append(line)
    if len(body) < 2 or _cells(body[0]) != header or not SEPARATOR.fullmatch(body[1].strip()):
        _fail(rel, f"`{heading}` table header is not: | {' | '.join(header)} |")
    rows = [_cells(line) for line in body[2:]]
    for row in rows:
        if len(row) != len(header):
            _fail(rel, f"`{heading}` row has {len(row)} cells, not {len(header)}: {row}")
    return rows


def _service_row(
    cells: tuple, touched: set[str], withdrawn: set[str], live_touched: set[str], rel: str
) -> ServiceRow:
    service, layer, _, introduced_in, calls = cells
    if layer not in LAYERS:
        _fail(rel, f"{service}: Layer {layer!r} is not one of {', '.join(LAYERS)}")
    if service not in touched:
        return ServiceRow(service=service, layer=layer, calls=None)  # a referenced row
    if not calls:
        _fail(rel, f"{service}: a declaring row with a blank `Calls` (write `none`)")
    return ServiceRow(
        service=service,
        layer=layer,
        calls=_calls(calls),
        stranded=introduced_in in withdrawn and service not in live_touched,
    )


def _calls(cell: str) -> tuple[Call, ...]:
    if cell == NO_CALLS:
        return ()
    result = []
    for item in _list(cell):
        m = QUEUED.fullmatch(item)
        result.append(
            Call(callee=m.group(1), queued=True) if m else Call(callee=item, queued=False)
        )
    return tuple(result)


def _cells(line: str) -> tuple[str, ...]:
    """A table row's cells, split on unescaped `|` only; `\\|` in a cell reads as `|`.

    The reader doesn't decide whether a cell may hold a `|` (T2-D22 (11)).
    """
    row = line.strip()
    row = row.removeprefix("|")
    row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
    return tuple(cell.strip().replace("\\|", "|") for cell in UNESCAPED_BAR.split(row))


def _list(cell: str) -> list[str]:
    return [item.strip() for item in cell.split(",") if item.strip()]


def _fail(rel: str, reason: str) -> None:
    raise PlumbError(f"{rel}: {reason}; {FIX}")
