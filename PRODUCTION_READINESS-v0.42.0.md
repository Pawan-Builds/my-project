# v0.42.0 production-readiness notes

## Controls included

- Organization membership and paid-feature entitlement enforcement reuse the existing FinOps spend API guard.
- Reports are read-only with respect to cloud resources and billing accounts.
- Aggregation is performed from reconciled imported line items; provider and currency are independent grouping keys.
- Credits are retained as negative amounts; currency conversion is intentionally absent.
- Unmatched tag values are explicit and are not guessed.
- Date interval and line-item counts are bounded; oversized requests fail with HTTP 413 rather than returning partial results.
- Resource tag keys and values have explicit length/control-character validation; oversized legacy tag display labels use a bounded prefix plus deterministic hash suffix.
- Successful reports are no-store and create a minimal audit record.
- No raw tag values are copied into audit details.
- No database schema migration is introduced.

## Required deployment acceptance

1. Run `make test-release-v042` on the release workstation with the same locked Python, Node, Terraform and Docker dependencies used for v0.41.
2. Confirm that all Python service tests, Ruff, TypeScript, Next.js production build, Terraform checks and Compose builds pass.
3. In a staging workspace, import a provider billing file containing multiple services, at least two resource-tag values, an untagged item and a credit. Compare every currency's `actual_spend`, `line_item_allocated` and `reconciliation_delta` with the source file.
4. Verify that a non-member gets the generic 404, a member without the FinOps entitlement is denied, and a valid member receives no-store headers.
5. Verify `spend.allocation_reported` audit entries and confirm that they contain filters/counts, not raw tag values.
6. Configure the allocation line-item cap consistently across all Architecture Advisor replicas and monitor 413 rates before changing it.

The implementation is locally regression-tested but not production-certified by itself. Cloud credentials, provider billing account canaries, a production database and a live browser session are not available in this build environment.
