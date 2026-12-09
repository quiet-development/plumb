"""Console (Client): calls Managers only."""

from sandbox.managers.ordering.contract import OrderingManager, PlaceOrderCommand


class Console:
    def __init__(self, ordering: OrderingManager) -> None:
        self._ordering = ordering

    def place(self, sku: str, quantity: int) -> int:
        return self._ordering.place_order(PlaceOrderCommand(sku=sku, quantity=quantity)).order_id
