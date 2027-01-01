# BYOC v0.40.0 — FinOps budget signal lifecycle

## Fixed

- Removed calendar-boundary assumptions from FinOps regression tests. Test clocks are injectable; reporting periods remain scoped to the actual reporting month.
- Budget threshold and forecast signals now refresh their evidence when spend is imported or corrected instead of retaining stale amounts.
- Budget signals resolve when corrected spend falls below the trigger, when a threshold is removed, or when a budget is paused.
- A resolved signal reopens with fresh evidence if its condition is triggered again in the same month. Acknowledged state is preserved while the condition remains active.
- Signal insertion uses a savepoint around the unique fingerprint so a concurrent duplicate signal cannot roll back an otherwise valid daily spend import.
- Resolved signals are queryable and cannot be acknowledged again.
- FinOps console explicitly labels resolved alerts.

## Compatibility

- No database schema migration is required. The existing `status` column stores the additional `resolved` state.
- Existing signal IDs and per-budget/per-period fingerprints remain stable.
- Provider billing metrics, currencies, entitlement checks, role checks and infrastructure approval boundaries are unchanged.
