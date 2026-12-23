"""The conformance check's three surfaces (T2-D2, T2-D20, T2-D21): modules, call edges and
operations. Each compares one cleared document's declaring rows with the code; operations also
records the referenced services no document has Contracts rows for (T2-D33).
"""

import re
from collections.abc import Iterable

from plumb.conformance.contracts import (
    CALL_EDGES,
    MATCH,
    MODULES,
    NO_CONTRACTS_ROWS,
    NO_CONTRACTS_ROWS_HERE,
    OPERATIONS,
    SHORTFALL,
    SURPLUS,
    ClassShape,
    CodeGraph,
    ConformanceReport,
    ContractModule,
    Finding,
    MethodShape,
    NotChecked,
    Surface,
)
from plumb.inputs.contracts import (
    LAYOUT_FILE,
    ContractRow,
    DesignDocument,
    LayoutService,
    PlumbError,
    ServiceLayout,
    ServiceRow,
    declared_services,
    documents_with_contracts,
    place_packages,
)

# T2-D21 (6): words of a lowercase ASCII letter then lowercase letters or digits, single spaces.
OPERATION_NAME = re.compile(r"[a-z][a-z0-9]*(?: [a-z][a-z0-9]*)*")
# The method names that some conforming operation name maps to (T2-D20 (2)).
METHOD_NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*)*")
UNDECLARED = "no Contracts row declares this operation"
# Reached only if the layout makes a Client of a service the document places in another layer.
NO_CONTRACT_MODULE = f"{LAYOUT_FILE} makes it a Client, with no contract module"
NO_NAME = "no conforming operation name maps to this method"
# T2-D16: a stranded service may never have been delivered, and its row can't be removed.
STRANDED = (
    "stranded: its introducing increment was withdrawn, so the document can't tell whether it "
    "was delivered (T2-D16)"
)


def method_name(operation: str) -> str:
    """T2-D20 (2): `place order` -> `place_order`."""
    return operation.replace(" ", "_")


class SurfacesEngine:
    def check(
        self,
        document: DesignDocument,
        layout: ServiceLayout,
        documents: Iterable[DesignDocument],
        code: CodeGraph,
        contract_modules: dict[str, ContractModule],
    ) -> ConformanceReport:
        if document.status != "cleared":
            raise PlumbError(f"{document.path}: status is {document.status}; check a cleared one")
        _check_operation_names(document)
        declaring = [row for row in document.services if row.calls is not None]
        in_force = (*documents, document)
        declared = declared_services(in_force)
        stranded = _stranded(in_force)
        return ConformanceReport(
            document=document.path,
            map=document.map,
            surfaces={
                MODULES: _modules(declaring, layout, code, declared, stranded),
                CALL_EDGES: _call_edges(declaring, layout, code, stranded),
                OPERATIONS: _operations(document, in_force, layout, code, contract_modules),
            },
        )


def _built(layout: ServiceLayout, code: CodeGraph, name: str) -> LayoutService | NotChecked:
    service = layout.service(name)
    if service is None:
        return NotChecked(name, f"no [services.{name}] in {LAYOUT_FILE}")
    if service.package not in code.modules:
        return NotChecked(name, f"package {service.package} not built")
    return service


def _stranded(documents: Iterable[DesignDocument]) -> frozenset[str]:
    """The services every in-force document that declares them has stranded (T2-D48 (5), as
    amended): a service another map declares live is expected built. The one reader of
    `row.stranded`; every surface takes this set."""
    flags: dict[str, list[bool]] = {}
    for d in documents:
        for row in d.services:
            if row.calls is not None:
                flags.setdefault(row.service, []).append(row.stranded)
    return frozenset(service for service, rows in flags.items() if all(rows))


def _modules(
    declaring: list[ServiceRow],
    layout: ServiceLayout,
    code: CodeGraph,
    declared: frozenset[str],
    stranded: frozenset[str],
) -> Surface:
    """A declared service with no package is a shortfall: conformance runs on a delivered map,
    where "not built yet" (T2-D47, the per-PR check) no longer holds (Juval, 2026-12-21). The
    one exception is a stranded service (`_stranded`), which may never have been built."""
    findings, not_checked = [], []
    for row in declaring:
        built = _built(layout, code, row.service)
        entry = layout.service(row.service)
        if isinstance(built, LayoutService):
            findings.append(Finding(MATCH, row.service, built.package))
        elif entry and row.service in stranded:
            not_checked.append(NotChecked(row.service, f"{built.reason}; {STRANDED}"))
        else:
            subject = entry.package if entry else ""
            findings.append(Finding(SHORTFALL, row.service, subject, built.reason))
    findings += _undeclared_packages(layout, code, declared)
    return Surface(findings=tuple(findings), not_checked=tuple(not_checked))


def _undeclared_packages(
    layout: ServiceLayout, code: CodeGraph, declared: frozenset[str]
) -> list[Finding]:
    """The surplus scan (T2-D22 (9)): a layout service package that no document declares. The
    partition is `place_packages`, which the refusals also call (T2-D36 (2)); an unplaced
    package is refused before any surface runs, so none reaches here.
    """
    owners = {s.package: s.name for s in layout.services}
    partition = place_packages(layout, code.modules)
    findings = [
        Finding(SURPLUS, owners[p], p, f"no cleared or revising document declares {owners[p]}")
        for p in partition.services
        if owners[p] not in declared
    ]
    return sorted(findings, key=lambda f: f.subject)


def _within(module: str, package: str) -> bool:
    return module == package or module.startswith(package + ".")


def _call_edges(
    declaring: list[ServiceRow], layout: ServiceLayout, code: CodeGraph, stranded: frozenset[str]
) -> Surface:
    findings, not_checked = [], []
    for row in declaring:
        built = _built(layout, code, row.service)
        if isinstance(built, NotChecked):
            not_checked.append(built)
            continue
        imported = {
            callee.name
            for module in code.modules
            if _within(module, built.package)
            for target in code.imports[module]
            for callee in layout.services
            if callee.name != built.name and _within(target, callee.package)
        }
        calls = [c.callee for c in row.calls or ()]
        for callee in calls:
            if callee in imported:
                findings.append(Finding(MATCH, row.service, callee))
            elif layout.service(callee) is None:
                reason = f"no [services.{callee}] in {LAYOUT_FILE}"
                findings.append(Finding(SHORTFALL, row.service, callee, reason))
            elif callee in stranded and isinstance(
                absent := _built(layout, code, callee), NotChecked
            ):
                reason = f"calls {callee}: {absent.reason}; {STRANDED}"
                not_checked.append(NotChecked(row.service, reason))
            else:
                reason = "in Calls; the code doesn't import it"
                findings.append(Finding(SHORTFALL, row.service, callee, reason))
        for callee in sorted(imported - set(calls)):
            findings.append(Finding(SURPLUS, row.service, callee, "imported; not in Calls"))
    return Surface(findings=tuple(findings), not_checked=tuple(not_checked))


def _operations(
    document: DesignDocument,
    documents: tuple[DesignDocument, ...],
    layout: ServiceLayout,
    code: CodeGraph,
    contract_modules: dict[str, ContractModule],
) -> Surface:
    """The population is services that have a contract module (T2-D32, T2-D33). The document's
    Layer excludes a Client, since the layout may name a contract module for one. If the two
    disagree on whether a declaring service is a Client, it is Not checked, never left out.
    """
    findings, not_checked = [], []
    for row in document.services:
        entry = layout.service(row.service)
        if row.layer == "Client":
            if row.calls is not None and entry and entry.layer != "Client":
                reason = f"a Client in this design document; {LAYOUT_FILE} makes it a {entry.layer}"
                not_checked.append(NotChecked(row.service, reason))
            continue
        with_rows = documents_with_contracts(documents, row.service)
        if row.calls is None:
            if entry and entry.contract and not with_rows:
                not_checked.append(NotChecked(row.service, NO_CONTRACTS_ROWS))
            continue
        rows = [c for c in document.contracts if c.service == row.service]
        built = _built(layout, code, row.service)
        if not rows:
            not_checked.append(NotChecked(row.service, _no_rows(with_rows)))
        elif isinstance(built, NotChecked):
            not_checked.append(built)
        elif built.contract is None:
            not_checked.append(NotChecked(row.service, NO_CONTRACT_MODULE))
        else:
            findings.extend(_service_operations(built, rows, contract_modules[built.contract]))
    return Surface(findings=tuple(findings), not_checked=tuple(not_checked))


def _no_rows(elsewhere: tuple[str, ...]) -> str:
    if not elsewhere:
        return NO_CONTRACTS_ROWS
    return f"{NO_CONTRACTS_ROWS_HERE}; rows in {', '.join(elsewhere)}"


def _service_operations(
    service: LayoutService, rows: list[ContractRow], module: ContractModule
) -> list[Finding]:
    where = f"[services.{service.name}.contracts]"
    for contract in dict.fromkeys(r.contract for r in rows):
        if contract not in service.bindings:
            raise PlumbError(
                f"{LAYOUT_FILE} {where}: {service.name} declares contract {contract}, which has "
                "no binding; add `" + contract + ' = "<Class>"` (T2-D20 (1))'
            )
    if not module.found:
        return [
            Finding(
                SHORTFALL, service.name, _declared(r), f"contract module {module.module} not found"
            )
            for r in rows
        ]
    bound: dict[str, ClassShape | None] = {
        cls: module.classes.get(cls) for cls in service.bindings.values()
    }
    for cls, shape in bound.items():
        if shape is not None and not shape.is_protocol:
            raise PlumbError(
                f"{module.module}: {cls} is bound in {LAYOUT_FILE} {where} but is not a "
                "typing.Protocol; a service contract is a Protocol (T2-D21 (4))"
            )
    findings, used = [], set()
    for r in rows:
        cls = service.bindings[r.contract]
        shape = bound[cls]
        if shape is None:
            reason = (
                f"{cls} resolves to {module.outside[cls]}, outside {service.package}"
                if cls in module.outside
                else f"class {cls} not found in {module.module}"
            )
            findings.append(Finding(SHORTFALL, service.name, _declared(r), reason))
            continue
        method = next((m for m in shape.methods if m.name == method_name(r.operation)), None)
        if method is None:
            reason = f"no method {cls}.{method_name(r.operation)}"
            findings.append(Finding(SHORTFALL, service.name, _declared(r), reason))
            continue
        used.add((cls, method.name))
        want = MethodShape(method.name, (r.input,) if r.input else (), r.output or "None")
        if method == want:
            findings.append(Finding(MATCH, service.name, _declared(r), f"{cls}.{method.name}"))
        else:
            findings.append(Finding(SHORTFALL, service.name, _declared(r), _signature(want)))
            findings.append(
                Finding(SURPLUS, service.name, f"{cls}.{method.name}", _signature(method))
            )
    for cls, shape in bound.items():
        for m in shape.methods if shape else ():
            if (cls, m.name) not in used:
                reason = UNDECLARED if METHOD_NAME.fullmatch(m.name) else NO_NAME
                findings.append(Finding(SURPLUS, service.name, f"{cls}.{m.name}", reason))
    for shape in module.classes.values():
        if shape.is_protocol and shape.name not in bound:
            for m in shape.methods:
                reason = f"Protocol {shape.name} is not bound in {LAYOUT_FILE} {where}"
                findings.append(Finding(SURPLUS, service.name, f"{shape.name}.{m.name}", reason))
    return findings


def _declared(row: ContractRow) -> str:
    return f"{row.contract}: {row.operation}"


def _signature(m: MethodShape) -> str:
    return f"({', '.join(m.parameters)}) -> {m.returns or '?'}"


def _check_operation_names(document: DesignDocument) -> None:
    seen: dict[tuple[str, str], str] = {}
    for row in document.contracts:
        if not OPERATION_NAME.fullmatch(row.operation):
            raise PlumbError(
                f"{document.path}: {row.service} operation {row.operation!r} is not lowercase "
                "words separated by single spaces (T2-D21 (6))"
            )
        key = (row.service, method_name(row.operation))
        if key in seen:
            raise PlumbError(
                f"{document.path}: {row.service} declares {row.operation!r} twice "
                f"({seen[key]}, {row.contract}); operation names are unique per service"
            )
        seen[key] = row.contract
