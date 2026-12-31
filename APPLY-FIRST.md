# BYOC v0.34.0 + v0.35.0 implementation package

**Base:** v0.33.0 tested source.

**Package layout:** source files are stored at real project-relative paths in this ZIP. Copy/extract the ZIP into your repo root. The complete unified patch is also at `PATCHES/byoc-v0.34-v0.35-implementation.patch`.

**First:** read `PATCH-INSTRUCTIONS-v0.34-v0.35.md`; then run `make test-release-v034`, `make test-offsite-backup-v035` and `make validate-production-terraform-v035`.

**Safety:** do not run cloud, cluster, backup or restore acceptance on production without reviewing the target and runbook. Live mutation commands require exact target confirmation; restore commands are restricted to empty test databases.
