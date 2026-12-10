"""OrderingManager (Manager): implementation, a stub. Only the composition root imports it.

It depends on its callees' contracts, never their implementations.
"""

from sandbox.access.orders.contract import OrderAccess
from sandbox.engines.pricing.contract import PricingEngine
from sandbox.managers.ordering.contract import PlaceOrderCommand, PlaceOrderResult
from sandbox.utilities.clock.contract import Clock


class DefaultOrderingManager:
    def __init__(self, pricing: PricingEngine, orders: OrderAccess, clock: Clock) -> None:
        self._pricing = pricing
        self._orders = orders
        self._clock = clock

    def place_an_order(self, command: PlaceOrderCommand) -> PlaceOrderResult:
        raise NotImplementedError
