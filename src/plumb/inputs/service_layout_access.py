"""Reads the target repo's service layout (T2-D3), `service-layout.toml`."""

import tomllib
from pathlib import Path

from plumb.inputs.contracts import (
    LAYERS,
    LAYOUT_FILE,
    LayoutService,
    PlumbError,
    ReasonedPackage,
    ServiceLayout,
)


class ServiceLayoutAccess:
    def __init__(self, root: Path) -> None:
        self._path = root / LAYOUT_FILE

    def read(self) -> ServiceLayout:
        if not self._path.is_file():
            raise PlumbError(f"{LAYOUT_FILE}: not found at {self._path}")
        try:
            data = tomllib.loads(self._path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise PlumbError(f"{LAYOUT_FILE}: not valid TOML: {exc}") from exc
        return _layout(data)


def _layout(data: dict) -> ServiceLayout:
    root = _text(data, "root_package", LAYOUT_FILE)
    layers = data.get("layers", {})
    missing = [layer for layer in LAYERS if layer not in layers]
    if missing:
        raise PlumbError(f"{LAYOUT_FILE} [layers]: no package for {', '.join(missing)}")
    layer_packages = {layer: _under(root, str(layers[layer]), "[layers]") for layer in LAYERS}
    services = tuple(
        _service(name, body, root, layer_packages)
        for name, body in data.get("services", {}).items()
    )
    if not services:
        raise PlumbError(f"{LAYOUT_FILE}: no [services]")
    exemptions = tuple(
        _reasoned(f"exemptions.{name}", body, root)
        for name, body in data.get("exemptions", {}).items()
    )
    _reject_nested_services(services, exemptions)
    return ServiceLayout(
        root_package=root,
        layer_packages=layer_packages,
        composition_root=_reasoned("composition_root", data.get("composition_root"), root),
        services=services,
        exemptions=exemptions,
    )


def _service(name: str, body: dict, root: str, layer_packages: dict[str, str]) -> LayoutService:
    where = f"[services.{name}]"
    layer = _text(body, "layer", where)
    if layer not in LAYERS:
        raise PlumbError(
            f"{LAYOUT_FILE} {where}: layer {layer!r} is not one of {', '.join(LAYERS)}"
        )
    package = _under(layer_packages[layer], _text(body, "package", where), where)
    contract = body.get("contract")
    if contract is not None:
        contract = _under(package, str(contract), where)
    elif layer != "Client":
        raise PlumbError(f"{LAYOUT_FILE} {where}: a {layer} needs a contract module")
    return LayoutService(
        name=name,
        layer=layer,
        package=package,
        contract=contract,
        bindings=_bindings(body.get("contracts", {}), contract, f"[services.{name}.contracts]"),
    )


def _reject_nested_services(
    services: tuple[LayoutService, ...], exemptions: tuple[ReasonedPackage, ...]
) -> None:
    """A package under a layer is a service, an exemption or a grouping package, never two of
    them (T2-D22 (9)). Both checks stop at a service or an exemption package, so neither would
    see a service inside one (T2-D29)."""
    outers = [(f"services.{s.name}", s.package) for s in services]
    outers += [(e.name, e.package) for e in exemptions]
    for inner in services:
        for where, package in outers:
            if inner.package.startswith(package + "."):
                raise PlumbError(
                    f"{LAYOUT_FILE} [services.{inner.name}]: {inner.package} is inside {package}, "
                    f"the package of [{where}]. Make them peers, or make {package} a grouping "
                    "package (it has no entry of its own in the layout)"
                )


def _bindings(table: object, contract: str | None, where: str) -> dict[str, str]:
    """`<Contract> = "<Class>"`: the class in the contract module that a contract is bound to."""
    if not isinstance(table, dict):
        raise PlumbError(f"{LAYOUT_FILE} {where}: not a table of contract = class")
    if table and contract is None:
        raise PlumbError(f"{LAYOUT_FILE} {where}: a service with no contract module binds none")
    for name, cls in table.items():
        if not isinstance(cls, str) or not cls.isidentifier():
            raise PlumbError(f"{LAYOUT_FILE} {where}: {name} = {cls!r} is not a class name")
    return dict(table)


def _reasoned(where: str, body: object, root: str) -> ReasonedPackage:
    if not isinstance(body, dict):
        raise PlumbError(f"{LAYOUT_FILE}: no [{where}]")
    reason = _text(body, "reason", f"[{where}]")
    return ReasonedPackage(
        name=where, package=_under(root, _text(body, "package", where), where), reason=reason
    )


def _text(body: dict, key: str, where: str) -> str:
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PlumbError(f"{LAYOUT_FILE} {where}: `{key}` is missing or blank")
    return value.strip()


def _under(parent: str, module: str, where: str) -> str:
    if not module.startswith(parent + "."):
        raise PlumbError(f"{LAYOUT_FILE} {where}: {module!r} is not inside {parent!r}")
    return module
