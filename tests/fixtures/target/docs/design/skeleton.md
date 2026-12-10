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

- B1: a console user places an order and sees its order ID

## Decisions

- One service per layer (scratch:wayfinder/skeleton/03-layers.md)

## Services

| Service | Layer | Encapsulates | Introduced in | Calls |
|---------|-------|--------------|---------------|-------|
| Clock | Utility | how time is read | I1 | none |
| OrderAccess | ResourceAccess | how orders are stored | I3 | none |
| PricingEngine | Engine | how an order is priced | I5 | none |
| OrderingManager | Manager | the order-placing sequence | I7 | PricingEngine, OrderAccess, Clock |
| Console | Client | the console's prompts | I9 | OrderingManager |

## Contracts

| Service | Contract | Operation | Input | Output | Type pair |
|---------|----------|-----------|-------|--------|-----------|
| Clock | Clock | tell the time | | datetime | |
| OrderAccess | OrderAccess | record an order | RecordOrderSpec | OrderRow | Spec→Rows |
| PricingEngine | PricingEngine | price an order | PricingFacts | PricingPlan | Facts→Plan |
| OrderingManager | OrderingManager | place an order | PlaceOrderCommand | PlaceOrderResult | Command→Result |
| Console | Console | place an order | sku, quantity | order ID | |

## Increments

| ID | Increment | Kind | Pulse | Touches | Depends on | Order | Decided by | Published |
|----|-----------|------|-------|---------|------------|-------|------------|-----------|
| I1 | Clock: tell the time | | Utilities | Clock | | 1 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I2 | Utilities complete: the clock is integrated | foundation → I3 | Utilities | | I1 | 2 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I3 | OrderAccess: record orders | | ResourceAccess | OrderAccess | I2 | 3 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I4 | ResourceAccess complete: order storage is integrated | foundation → I5 | ResourceAccess | | I3 | 4 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I5 | PricingEngine: price an order | | Engines | PricingEngine | I4 | 5 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I6 | Engines complete: pricing is integrated | foundation → I7 | Engines | | I5 | 6 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I7 | OrderingManager: place an order | | Managers | OrderingManager | I6 | 7 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I8 | Managers complete: ordering is integrated | foundation → I9 | Managers | | I7 | 8 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I9 | Console: take an order | | Clients | Console | I8 | 9 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I10 | Clients complete: the console is integrated | foundation → I11 | Clients | | I9 | 10 | scratch:wayfinder/skeleton/03-layers.md | r1 |
| I11 | Console: place an order end to end | vertical (B1) | Behaviours | | I10 | 11 | scratch:wayfinder/skeleton/03-layers.md | r1 |

## Rules and planning assumptions

- Rule: at most 2 changed services (new or modified) per increment.
- Rule: an Engine may call ResourceAccess. The Manager owns the unit of work; an Engine reads and writes through ResourceAccess inside it and never opens or commits one.
- Rule: build by layers, in pulses in this order: Utilities and build infrastructure, Resources, ResourceAccess, Engines, Managers, Clients, then Behaviours. Utilities and Managers may take more than one pulse, numbered (`Managers 2`), when a service calls a same-layer service new in this map. Within a pulse, one service per increment and no `Depends on` between increments. Each layer pulse closes with its pulse milestone, and every increment in the next pulse depends only on that pulse milestone. Behaviours holds one `vertical (B<n>)` row per behaviour the proving path doesn't carry.
