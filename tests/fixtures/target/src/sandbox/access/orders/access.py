"""OrderAccess (ResourceAccess): implementation, a stub. Only the composition root imports it."""

from sandbox.access.orders.contract import OrderRow, RecordOrderSpec


class InMemoryOrderAccess:
    def record(self, spec: RecordOrderSpec) -> OrderRow:
        raise NotImplementedError
