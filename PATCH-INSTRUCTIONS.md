# BYOC incremental release instructions

The current hotfix is **v0.23.3 — Consolidated CI/CD reliability** on top of v0.23.2.

Follow [`PATCH-INSTRUCTIONS-v0.23.3.md`](PATCH-INSTRUCTIONS-v0.23.3.md) to install the import-path, entitlements, Terraform-format and dashboard-route fixes. Review [`BUILD_STATUS-v0.23.3.md`](BUILD_STATUS-v0.23.3.md) for the checks actually run and remaining hosted CI gates.

This patch has no database migration and does not replace `.env`, credentials, customer data, Docker volumes or Terraform state. Keep all lint, formatter, route and downstream publishing checks enabled.
