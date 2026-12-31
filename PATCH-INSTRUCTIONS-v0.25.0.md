# Apply BYOC v0.25.0 — Customer acceptance and runtime integration gate

**Baseline:** v0.24.1 (v0.24.0 full-platform release validation plus the Ruff corrections). Apply this as an additive overlay to the existing repository. Do not replace `.env`, the Keycloak realm, PostgreSQL/Redis volumes, customer data, Terraform state or credentials.

## Files changed

- `.env.example`
- `.github/workflows/full-platform-release-validation.yml`
- `scripts/customer_acceptance_v0221.py` (existing CLI path retained for compatibility)
- `scripts/ci/smoke-compose-stack.sh`
- `scripts/tests/test_customer_acceptance_v0221.py`
- `scripts/tests/test_compose_stack_smoke.py`
- `CHANGELOG.md`, `CHANGELOG-v0.25.0.md`
- `BUILD_STATUS.md`
- `PRODUCTION_READINESS.md`, `PRODUCTION_READINESS-v0.25.0.md`
- `docs/operations/customer-acceptance-v0250.md`
- `docs/releases/product-capability-matrix-v0.25.0.md`
- `PATCH-INSTRUCTIONS.md`, `PATCH-INSTRUCTIONS-v0.25.0.md`
- `PATCH-FILES-v0.25.0.txt`

No database migration or new third-party dependency is required.

## Important behavior

- The acceptance default browser origin is `http://localhost:3000`, not `http://127.0.0.1:3000`. Keep dashboard, Keycloak and `CORS_ORIGINS` on one canonical browser hostname.
- CORS preflight checks use only OPTIONS requests and do not send credentials.
- Authenticated customer acceptance uses GET requests only. It does not create a workspace or change the preferred workspace.
- Workspace acceptance validates that the selected organization is actually a membership of the authenticated OIDC subject and that the server-side preferred workspace is the expected organization.
- The full-platform container smoke now includes the enhanced acceptance runner. It fails if a browser CORS, route, catalogue, pricing or public dashboard contract fails.

## Apply and inspect

```bash
cd /mnt/d/startup.v2/startupV2

git status --short
unzip -o ~/Downloads/byoc-v0.25.0-customer-acceptance-patch.zip -d .
git diff --check
```

Review the diff before committing. Do not run `docker compose down -v`, `docker volume prune`, or any database reset command.

## Local checks

```bash
source .venv/bin/activate

python -m pytest -q scripts/tests
python -m compileall -q services packages scripts
ruff check services packages scripts
bash -n scripts/ci/smoke-compose-stack.sh

# The stack must already be running. This is read-only.
bash scripts/ci/smoke-compose-stack.sh
```

Expected new scripts suite result for the patch-authoring baseline: **38 passed**. Your full repository test result should include these updated script tests. Ruff and full release gate must pass in your own `.venv` before pushing.

## Authenticated workspace acceptance

Follow `docs/operations/customer-acceptance-v0250.md` with a dedicated test workspace and a short-lived OIDC access token held only in `BYOC_ACCEPTANCE_TOKEN`. Do not use a production customer token for initial validation. The report must not contain the token.

## Stage and push

Stage only the listed application, test, workflow and documentation paths. Inspect `git diff --cached --check`, `git diff --cached --stat` and `git diff --cached` before committing. Then push to `main` and require every full-platform release workflow job to pass.

This is a production-assurance patch, not a certification. Real provider, BuildKit, deployment-agent, billing, security and recovery acceptance remain mandatory as recorded in `PRODUCTION_READINESS-v0.25.0.md`.
