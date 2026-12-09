"""PricingEngine (Engine): implementation, a stub. Only the composition root imports it."""

from sandbox.engines.pricing.contract import PricingFacts, PricingPlan


class FlatPricingEngine:
    def price(self, facts: PricingFacts) -> PricingPlan:
        raise NotImplementedError
