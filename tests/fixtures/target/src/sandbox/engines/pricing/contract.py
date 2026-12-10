"""PricingEngine (Engine): Facts -> Plan."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class PricingFacts:
    sku: str
    quantity: int


@dataclass(frozen=True)
class PricingPlan:
    total_cents: int


class PricingEngine(Protocol):
    def price_an_order(self, facts: PricingFacts) -> PricingPlan: ...
