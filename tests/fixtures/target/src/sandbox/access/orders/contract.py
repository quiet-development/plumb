"""OrderAccess (ResourceAccess): Spec -> Rows."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RecordOrderSpec:
    sku: str
    quantity: int
    total_cents: int


@dataclass(frozen=True)
class OrderRow:
    order_id: int
    sku: str
    quantity: int
    total_cents: int


class OrderAccess(Protocol):
    def record_an_order(self, spec: RecordOrderSpec) -> OrderRow: ...
