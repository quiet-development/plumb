---
format: wayfinder-design/2
map: skeleton
status: cleared
revision: 1
changed: []
---

# Skeleton

## Destination

A console places an order end to end.

- B1: a console user places an order and sees its total

## Decisions

- One service per layer (scratch:wayfinder/skeleton/03-layers.md)

## Services

| Service | Layer | Encapsulates | Introduced in | Calls |
|---------|-------|--------------|---------------|-------|
| Clock | Utility | how time is read | I1 | none |
| OrderAccess | ResourceAccess | how orders are stored | I2 | none |
| PricingEngine | Engine | how an order is priced | I3 | none |
| OrderingManager | Manager | the order-placing sequence | I4 | PricingEngine, OrderAccess, Clock |
| Console | Client | the console's prompts | I5 | OrderingManager |

## Contracts

| Service | Contract | Operation | Input | Output | Type pair |
|---------|----------|-----------|-------|--------|-----------|
| OrderingManager | Ordering | place order | PlaceOrderCommand | PlaceOrderResult | Command→Result |

## Increments

| ID | Increment | Kind | Pulse | Touches | Depends on | Order | Decided by | Published |
|----|-----------|------|-------|---------|------------|-------|------------|-----------|
| I1 | Clock: read the time | | Utilities | Clock | | 1 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I2 | OrderAccess: store orders | | ResourceAccess | OrderAccess | I1 | 2 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I3 | PricingEngine: price an order | | Engines | PricingEngine | I2 | 3 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I4 | OrderingManager: place an order | | Managers | OrderingManager | I3 | 4 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I5 | Console: place an order end to end | vertical (B1) | Behaviours | Console | I4 | 5 | scratch:wayfinder/skeleton/03-layers.md | r1 |

## Rules and planning assumptions

- Rule: at most 2 changed services (new or modified) per increment.
