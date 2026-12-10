"""Chooses each service's latest declaration (DB-D22) and checks layers (T2-D3).

- A declaration is the `Calls` of a declaring row; never the union across documents.
- Cleared documents are ordered by cross-map `Depends on`: a document that depends on another
  map's increment comes after that map's document. The latest declaring documents are the
  ones no other declaring document comes after. If they disagree, plumb fails: the order is
  wayfinder's to fix.
- A service with a declaring row in a `revising` document keeps its committed rules.
- The design document is authoritative for the layer of any service it names; the layout's
  layer must agree with it.
"""

from plumb.config.contracts import Declaration, Declarations
from plumb.inputs.contracts import LAYOUT_FILE, DesignDocument, PlumbError, ServiceLayout


class DeclarationEngine:
    def declarations(
        self, layout: ServiceLayout, documents: tuple[DesignDocument, ...]
    ) -> Declarations:
        _check_unique_maps(documents)
        cleared = [d for d in documents if d.status == "cleared"]
        _check_layers(layout, cleared)
        after = _after(documents)
        declared: dict[str, Declaration] = {}
        for service in _declared_names(cleared):
            declared[service] = _latest(service, cleared, after)
        revising = frozenset(
            row.service
            for d in documents
            if d.status == "revising"
            for row in d.services
            if row.calls is not None
        )
        return Declarations(declared=declared, revising=revising)


def _check_unique_maps(documents: tuple[DesignDocument, ...]) -> None:
    seen: dict[str, str] = {}
    for d in documents:
        if d.map in seen:
            raise PlumbError(f"{d.path} and {seen[d.map]} both have map: {d.map}")
        seen[d.map] = d.path


def _check_layers(layout: ServiceLayout, cleared: list[DesignDocument]) -> None:
    for d in cleared:
        for row in d.services:
            placed = layout.service(row.service)
            if placed is None:
                raise PlumbError(
                    f"{d.path}: {row.service} has no [services.{row.service}] in {LAYOUT_FILE}"
                )
            if placed.layer != row.layer:
                raise PlumbError(
                    f"{row.service}: {d.path} says {row.layer}, {LAYOUT_FILE} says "
                    f"{placed.layer}; the design document is authoritative (T2-D3): "
                    f"change {LAYOUT_FILE}"
                )


def _after(documents: tuple[DesignDocument, ...]) -> dict[str, set[str]]:
    """map -> every map whose document comes before it (transitively)."""
    direct = {d.map: set(d.depends_on_maps) for d in documents}
    result: dict[str, set[str]] = {}
    for start, first in direct.items():
        seen: set[str] = set()
        stack = list(first)
        while stack:
            m = stack.pop()
            if m not in seen:
                seen.add(m)
                stack.extend(direct.get(m, ()))
        result[start] = seen
    return result


def _declared_names(cleared: list[DesignDocument]) -> list[str]:
    names: list[str] = []
    for d in cleared:
        for row in d.services:
            if row.calls is not None and row.service not in names:
                names.append(row.service)
    return names


def _latest(service: str, cleared: list[DesignDocument], after: dict[str, set[str]]) -> Declaration:
    candidates = [
        (d, row)
        for d in cleared
        for row in d.services
        if row.service == service and row.calls is not None
    ]
    latest = [
        (d, row)
        for d, row in candidates
        if not any(d.map in after[other.map] for other, _ in candidates if other is not d)
    ]
    first_doc, first_row = latest[0]
    for d, row in latest[1:]:
        if set(row.calls) != set(first_row.calls):
            raise PlumbError(
                f"{service}: {first_doc.path} and {d.path} declare different `Calls`, and "
                "neither document comes after the other by cross-map `Depends on`; "
                "revise the maps in wayfinder"
            )
    return Declaration(service=service, calls=first_row.calls, source=first_doc.path)
