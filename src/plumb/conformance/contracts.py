"""DTOs shared by the conformance subsystem's layers."""

from dataclasses import dataclass

# Finding values (T2-D2, T2-D21 (1)).
MATCH = "match"
SURPLUS = "surplus"
SHORTFALL = "shortfall"

# The three surfaces, in report order.
MODULES = "modules"
CALL_EDGES = "call_edges"
OPERATIONS = "operations"
SURFACES = (MODULES, CALL_EDGES, OPERATIONS)

NO_CONTRACTS_ROWS = "no Contracts rows in any cleared design document"
NO_CONTRACTS_ROWS_HERE = "no Contracts rows in this design document"


# What the code has (read by CodeAccess).


@dataclass(frozen=True, slots=True)
class CodeGraph:
    modules: frozenset[str]  # every module under the root package
    imports: dict[str, frozenset[str]]  # module -> modules it imports directly, inside the root


@dataclass(frozen=True, slots=True)
class MethodShape:
    name: str
    parameters: tuple[str, ...]  # annotation of each parameter besides `self`; "" if none
    returns: str  # the return annotation; "" if none


@dataclass(frozen=True, slots=True)
class ClassShape:
    name: str
    is_protocol: bool  # a direct `typing.Protocol` subclass
    methods: tuple[MethodShape, ...]  # public methods defined on the class, in source order


@dataclass(frozen=True, slots=True)
class ContractModule:
    module: str
    found: bool
    # Classes defined in the module, and re-exports that resolve inside the service's package
    # (T2-D22 (8)), by the name the module gives them.
    classes: dict[str, ClassShape]
    outside: dict[str, str]  # a name imported from outside the service's package -> its target


# What the check reports.


@dataclass(frozen=True, slots=True)
class Finding:
    finding: str  # match | surplus | shortfall
    service: str | None  # None: a surplus package no layout entry names
    subject: str  # a package, a callee, `<Contract>: <operation>` or `<Class>.<method>`
    detail: str = ""


@dataclass(frozen=True, slots=True)
class NotChecked:
    """A service a surface could not compare. Never a finding, never a match (T2-D21 (1))."""

    service: str
    reason: str


@dataclass(frozen=True, slots=True)
class Surface:
    findings: tuple[Finding, ...]
    not_checked: tuple[NotChecked, ...]


@dataclass(frozen=True, slots=True)
class ConformanceReport:
    document: str
    map: str
    surfaces: dict[str, Surface]  # keyed by SURFACES

    @property
    def ok(self) -> bool:
        return all(f.finding == MATCH for s in self.surfaces.values() for f in s.findings)


@dataclass(frozen=True, slots=True)
class ConformanceResult:
    ok: bool
    json: str  # the record
    markdown: str  # rendered from the record
