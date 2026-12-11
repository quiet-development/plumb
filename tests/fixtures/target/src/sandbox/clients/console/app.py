"""Console (Client): calls Managers and Utilities only."""

from sandbox.managers.ordering.contract import Ordering, PlaceOrderCommand


class Console:
    def __init__(self, ordering: Ordering) -> None:
        self._ordering = ordering

    def place(self, sku: str, quantity: int) -> int:
        return self._ordering.place_an_order(PlaceOrderCommand(sku=sku, quantity=quantity)).order_id
