# BYOC incremental release instructions

The current hotfix is **v0.23.1 — CI/CD reliability** on top of v0.23.0.

Follow [`PATCH-INSTRUCTIONS-v0.23.1.md`](PATCH-INSTRUCTIONS-v0.23.1.md) to apply the additive CI/dashboard corrections and rerun the complete GitHub Actions workflows. Review [`BUILD_STATUS-v0.23.1.md`](BUILD_STATUS-v0.23.1.md) for the tests actually run and the checks still required.

This patch has no database migration and does not replace `.env`, credentials, customer data, Docker volumes or Terraform state. Do not relax lint rules or bypass downstream image-publishing dependencies.

Historical release instructions remain in the versioned patch notes.
