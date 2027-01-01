# v0.40.0 production-readiness boundaries

## Implemented in source

- Monthly budget evaluation remains period-scoped; dates from the prior month do not contribute to the current month's actual or forecast.
- Budget signal evidence is refreshed on repeated evaluations. Corrections can resolve conditions, and a later trigger reopens the same deduplicated signal.
- Acknowledged signals stay acknowledged while their triggering condition remains active.
- Concurrent duplicate signal insertion is isolated with a database savepoint and does not intentionally abort the enclosing spend import.
- The API accepts `open`, `acknowledged`, and `resolved` signal filters. Resolved signals reject acknowledgement with HTTP 409.

## Required before promotion

1. Run `make test-release-v040` in the complete development environment.
2. Run the architecture-advisor test suite against the target PostgreSQL version, not only SQLite test fixtures.
3. Exercise simultaneous imports for the same organization/provider/account/region/day and simultaneous threshold crossings in staging.
4. Verify updated, acknowledged, resolved and reopened alert behavior in a signed-in workspace.
5. Confirm FinOps provider metrics and imported totals against customer billing exports before enabling budget alert operations.
6. Verify the deployed dashboard build and all nine service readiness endpoints.

## Not claimed

- No cloud billing statement reconciliation, accounting certification or FX conversion is provided.
- The patch does not automatically change customer infrastructure or cloud resources.
- Unit tests do not establish production database concurrency behavior or live browser acceptance.
