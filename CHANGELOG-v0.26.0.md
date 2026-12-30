# BYOC v0.26.0 — worker sandbox hardening

- Hardened infrastructure, pipeline, provisioning and preview-sweeper workers at the Compose container boundary.
- Added static Compose and live Docker-inspect policy validation.
- Added worker security regression tests and integrated the runtime policy check into the full-stack smoke.
- Added resource-limit overrides for constrained local environments.
- No DB migration, customer-data change, payment change, cloud IAM change or customer-resource mutation.
- This is defense-in-depth, not per-job VM/microVM isolation or production certification.
