# Apply BYOC v0.40.0 — FinOps signal lifecycle

This is a source-overlay patch for the v0.39.0 project tree. It does not include customer data, `.env` files, credentials, local virtual environments, `node_modules`, Docker volumes, Terraform state or cloud resources.

## 1. Back up the current checkout

From the project root, commit or back up your current working tree first. Do not remove or recreate Docker volumes.

```bash
git status --short
git add -A
git commit -m "checkpoint before BYOC v0.40.0"
```

Skip the commit only when the working tree is already committed and backed up.

## 2. Extract the patch at the repository root

Copy this ZIP into the root of `startupV2` and run:

```bash
unzip -o byoc-v0.40.0-finops-signal-lifecycle.zip -d .
```

The ZIP contains files at their repository-relative paths.

## 3. Run the targeted checks

```bash
source .venv/bin/activate
make test-finops-signal-lifecycle-v040
make test-finops-connectors-v038
ruff check services/architecture-advisor-service/app/finops.py services/architecture-advisor-service/tests/test_finops.py
python -m compileall -q services packages scripts
cd web/dashboard
npm run check:routes
npm run check:product
npm run check:interactivity
```

## 4. Run the full inherited release gate

Return to the repository root and run:

```bash
make test-release-v040
```

This inherits v0.39 and earlier release gates, including dashboard lint/build, Docker Compose validation, observability checks and Terraform checks. Use the same environment and tools required by your existing v0.39 release gate.

## Behavior change

FinOps budget signals now refresh current spend evidence, resolve when a correction or policy change clears the condition, and reopen with the same ID if the condition is triggered again. Acknowledgements are preserved while the condition remains active. `GET /v1/finops/signals` supports `status=resolved`; acknowledging a resolved signal returns HTTP 409. No database migration is required.

Monthly calculations remain month-scoped. Prior-month observations remain in spend history but do not contribute to the current month's budget metrics.
