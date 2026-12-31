# BYOC v0.34.0 — Critical live acceptance gates

- PostgreSQL schema and TLS gate for all eight services.
- Cilium/Kubernetes execution isolation and opt-in allow/deny egress probe.
- AWS/Azure/GCP identity and basic create/destroy canaries.
- Docker Compose, Kubernetes and Helm partial-failure/recovery acceptance.
- Make targets and CI Terraform validation.

Live environments are not simulated by the tests. See `docs/operations/v0.34-v0.35-critical-readiness.md`.
