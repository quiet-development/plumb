"""OrderAccess (ResourceAccess): implementation, a stub. Only the composition root imports it."""

from sandbox.access.orders.contract import OrderRow, RecordOrderSpec


class InMemoryOrderAccess:
    def record_an_order(self, spec: RecordOrderSpec) -> OrderRow:
        raise NotImplementedError
