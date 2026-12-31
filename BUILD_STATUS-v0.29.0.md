# BYOC v0.29.0 build status

## Implemented

v0.29.0 adds bounded Linux process controls around Terraform and its provider-plugin descendants, bounded output capture, process-group termination on timeout/output overflow, fixed Terraform child `PATH`, trusted executable checks, owner-only temporary workspaces, symlink/ownership checks on the workspace root, and visible workspace-cleanup failures. The shared runner is also used for read-only refresh-only drift scans.

No database migration is required. The full-platform backend test matrix automatically collects the added provisioning-service tests, and `make test-release-v029` extends the v0.28 release gate without removing existing checks.

## Validation performed in the patch-authoring environment

- Full provisioning-service suite: **101 passed, 1 skipped**.
- All script tests: **76 passed**. The dedicated v0.29 child-process sandbox tests are included in the full provisioning-service suite.
- Python test warnings: 76 SQLAlchemy SQLite datetime-adapter deprecation warnings; no test failures.
- The skipped test is the existing real-PostgreSQL integration test, which requires a disposable PostgreSQL database and is separately enforced by the v0.28 release target/CI job.

## Not run here

- Ruff is not installed in this authoring environment.
- Docker Compose validation, live worker runtime inspection, container image builds, the PostgreSQL 16 integration test and hosted GitHub Actions were not run here.
- No AWS/Azure/GCP staging apply, IAM review, fault-injection exercise or security penetration test was performed.

Python compileall, Compose YAML parsing/process-limit wiring checks and `git diff --check` also passed. These results validate the source-level Python suite only. They do not certify the platform or the release for customer production traffic. Run the commands in `PATCH-INSTRUCTIONS-v0.29.0.md` and require a green full-platform GitHub Actions run before promotion.
