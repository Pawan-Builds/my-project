# FinOps budget signal lifecycle (v0.40)

## Signal identity

Budget threshold signals keep the existing fingerprint `budget:<budget-id>:<YYYY-MM>:<threshold>`. Forecast signals keep `forecast:<budget-id>:<YYYY-MM>`. Re-importing or correcting spend therefore updates the existing signal rather than creating duplicates.

## State transitions

- `open` → `acknowledged`: an authorized workspace member acknowledges an active signal.
- `open` or `acknowledged` → `resolved`: the current reporting-period condition no longer holds, the threshold is removed, or the budget is paused.
- `resolved` → `open`: a later evaluation in the same reporting period crosses the condition again. The same signal ID is reused and the old acknowledgement is cleared.
- An active acknowledged signal stays acknowledged while its evidence is refreshed.

Resolved signals can be listed with `GET /v1/finops/signals?org_id=<id>&status=resolved`. Attempting to acknowledge a resolved signal returns HTTP 409.

## Period boundary

Monthly actual and forecast metrics include observations from the first calendar day of the reporting month through the reporting date. Previous-month cost observations remain visible in spend history but do not contribute to the current month's budget calculations. Tests inject a reporting date to cover boundaries such as December 31 → January 1 without relying on the host clock.

## Operational checks

Run:

```bash
make test-finops-signal-lifecycle-v040
make test-release-v040
```

Before production promotion, also test the insert race and observation replacement behavior using the actual PostgreSQL deployment version.
