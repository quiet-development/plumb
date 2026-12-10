"""PricingEngine (Engine): implementation, a stub. Only the composition root imports it."""

from sandbox.engines.pricing.contract import PricingFacts, PricingPlan


class FlatPricingEngine:
    def price_an_order(self, facts: PricingFacts) -> PricingPlan:
        raise NotImplementedError
