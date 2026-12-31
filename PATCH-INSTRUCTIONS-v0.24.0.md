# Apply BYOC v0.24.0

## Baseline

Apply this incremental patch on top of the v0.23.4 code changes already pushed to `main`.

## Files changed

- `.github/workflows/full-platform-release-validation.yml` (new)
- `Makefile` (new v0.24 validation targets)
- `scripts/ci/smoke-compose-stack.sh` (new Compose HTTP smoke checks)
- `scripts/tests/test_compose_stack_smoke.py` (tests for the smoke-check script)
- `CHANGELOG.md`
- `CHANGELOG-v0.24.0.md` (new)
- `BUILD_STATUS.md`
- `BUILD_STATUS-v0.24.0.md` (new)
- `PATCH-INSTRUCTIONS.md`
- `PATCH-INSTRUCTIONS-v0.24.0.md` (new)
- `PATCH-FILES-v0.24.0.txt` (new)
- `PATCH-MANIFEST-v0.24.0.txt` (new)

## Local prerequisites

- Activate the repository's `.venv` and install `requirements-dev.txt`.
- Node.js 26 and npm.
- Docker Engine with Docker Compose v2.
- Terraform 1.10.5 on `PATH`.

## Local validation

```bash
python -m pip install -r requirements-dev.txt
(cd web/dashboard && npm ci --no-audit --no-fund)
make test-release-v024
```

The Make target runs Ruff over backend/shared/scripts code, compiles Python sources, runs every backend service and shared-package test target, runs all `scripts/tests`, checks and builds the dashboard, validates every provisioning Terraform template, validates Compose, and builds every Compose application image. It does not start or stop your local service stack, publish images, or apply infrastructure. The hosted GitHub Actions container job separately creates fresh isolated CI volumes, starts the complete Compose stack, probes all nine APIs plus Keycloak and the dashboard, and stops the stack without deleting volumes. This runtime smoke is intentionally kept off the local Make target so it cannot interfere with your existing local databases, workspaces, or queued workers.

## Apply and push

From the project root:

```bash
git status --short
git diff --check
git diff -- .github/workflows/full-platform-release-validation.yml Makefile
```

Review the changes, then stage only the patch files:

```bash
git add \
  .github/workflows/full-platform-release-validation.yml \
  Makefile \
  scripts/ci/smoke-compose-stack.sh \
  scripts/tests/test_compose_stack_smoke.py \
  CHANGELOG.md CHANGELOG-v0.24.0.md \
  BUILD_STATUS.md BUILD_STATUS-v0.24.0.md \
  PATCH-INSTRUCTIONS.md PATCH-INSTRUCTIONS-v0.24.0.md \
  PATCH-FILES-v0.24.0.txt PATCH-MANIFEST-v0.24.0.txt

git diff --cached --check
git diff --cached --stat
git diff --cached
```

Commit and push:

```bash
git commit -m "ci: add full-platform release validation gate"
git push origin main
```

## Expected GitHub Actions jobs

1. Eleven isolated test suites: nine backend services, the shared package and scripts.
2. Backend Ruff and Python compilation.
3. Dashboard lint and production build.
4. Terraform formatting and template validation.
5. Compose configuration, all application image builds, full stack startup and HTTP readiness probes.
6. Full-platform release gate (succeeds only when every validation job succeeds).

This workflow builds images but does not publish them. Existing service workflows continue to own GHCR publishing. Do not treat the project as production-certified from CI alone; complete live cloud, billing, security, recovery, and customer-acceptance gates separately.
