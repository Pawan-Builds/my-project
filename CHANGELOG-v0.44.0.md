# BYOC v0.44.0 — FinOps-aware infrastructure change approval

- Added an owner/admin cost-impact review bound to the exact saved Terraform plan digest and target/configuration fingerprint.
- Added a private service-to-service FinOps preflight that compares the customer-declared monthly delta with matching active budgets by organisation, cloud provider, account, region and currency.
- Persisted immutable review evidence and an audit event in additive PostgreSQL migration `0010_cost_impact_review.sql`.
- Rechecked the current budget at API approval time and worker apply time; unavailable required FinOps checks fail closed, and over-budget plans are blocked by default.
- Added API, schema, migration and regression coverage. Customer estimates remain estimates, not provider price quotes or invoice guarantees.
