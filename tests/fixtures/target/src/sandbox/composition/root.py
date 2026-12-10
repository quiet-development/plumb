"""Composition root: it wires each service to its callees, so it is the one package that
imports implementation modules (DB-D22)."""

from sandbox.access.orders.access import InMemoryOrderAccess
from sandbox.clients.console.app import Console
from sandbox.engines.pricing.engine import FlatPricingEngine
from sandbox.managers.ordering.manager import DefaultOrderingManager
from sandbox.utilities.clock.clock import SystemClock


def build_console() -> Console:
    ordering = DefaultOrderingManager(
        pricing=FlatPricingEngine(), orders=InMemoryOrderAccess(), clock=SystemClock()
    )
    return Console(ordering=ordering)
