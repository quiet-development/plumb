"""OrderingManager (Manager): Command -> Result."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class PlaceOrderCommand:
    sku: str
    quantity: int


@dataclass(frozen=True)
class PlaceOrderResult:
    order_id: int
    total_cents: int


class OrderingManager(Protocol):
    def place_order(self, command: PlaceOrderCommand) -> PlaceOrderResult: ...
