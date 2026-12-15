# BYOC Platform v0.17.0 — Governance & Drift Detection

This is an additive ZIP overlay for the existing `Startup.v2/startupV2` repository after v0.16.0. It preserves AWS, Azure and GCP provisioning and does not reset databases, Keycloak data, Docker volumes or customer Terraform state.

## Included

- Workspace-scoped, versioned governance policy.
- AWS/Azure/GCP Terraform refresh-only drift assessment jobs.
- Metadata-only findings; no sensitive Terraform before/after values are persisted.
- Severity classification for destroy, replacement, sensitive-resource and ordinary configuration drift.
- Finding acknowledgement and automatic resolution after a later clean assessment.
- Manual remediation proposals with owner/admin decision and acknowledgement gate.
- Governance dashboard and navigation entry.
- Additive PostgreSQL migration `0006_governance_drift.sql`.

## 1. Checkpoint the project

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.17.0"
```

Do not commit `.env`, `secrets/`, credentials, token files, Terraform state, saved plans or customer data.

## 2. Extract the ZIP into the existing repository root

```bash
unzip -o ~/Downloads/byoc-governance-drift-detection-patch-v0.17.0.zip -d .
```

Do not replace `.env` and do not run `docker compose down -v`.

## 3. Database migration

For local development, keep your current `PROVISIONING_AUTO_CREATE_SCHEMA=true` setting if that is how v0.16.0 is running. The ORM will create the governance tables and add the job context column when it initializes.

For an explicit versioned migration (recommended for production-like testing), run:

```bash
docker compose up -d postgres
make migrate-provisioning-v017
```

The target replays the existing additive provisioning migrations v0.9, v0.10, v0.11, v0.15, v0.16 and then applies v0.17. Each migration is designed to be repeatable. Back up the `provisioning` database first.

For production, set `PROVISIONING_AUTO_CREATE_SCHEMA=false` and apply migrations out of band before deploying the updated API/worker.

## 4. Install and test

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt

make test-governance
make test-provisioning
make test
```

If the complete `make test` command hits your shell/CI time limit, run the Makefile service test targets individually. A timeout is not a pass.

## 5. Build the dashboard and restart

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..

docker compose config --quiet
docker compose up --build -d provisioning-service provisioning-worker dashboard
```

Check:

```bash
docker compose ps -a
curl -fsS http://localhost:8009/health
curl -fsS http://localhost:8009/ready
docker compose logs --tail=150 provisioning-service provisioning-worker
```

Open `http://localhost:3000/console/governance`.

## 6. First drift assessment

1. Select a workspace.
2. Confirm the managed target is verified and the stack is already deployed.
3. Open Governance & drift.
4. Select the stack and click **Run read-only drift scan**.
5. Wait for the queued job to complete; refresh history if needed.
6. Review resource addresses, action names and policy findings.
7. Acknowledge findings after review.
8. Create a manual remediation proposal if operator follow-up is required.
9. An owner/admin may accept it only after all findings in that assessment are acknowledged.
10. Perform any actual correction through the customer change process or a future separately approved BYOC workflow. Accepting a proposal itself never executes an infrastructure change.

## Scope limits

- Drift scanning is initiated on demand; no scheduled scanner is included.
- It is limited to Terraform-managed stacks in the BYOC provisioning backend.
- It relies on provider refresh behavior and Terraform state; it is not a full cloud inventory diff or a replacement for cloud-native CSPM.
- Drift findings are not automatically remediated. Updates, replacements and deletes remain blocked by the current create-only apply policy.
- No automatic quarantine, IAM policy mutation, resource tagging or destroy operation is performed.

See `docs/provisioning/governance-v0.17.md` and `PRODUCTION_READINESS-v0.17.0.md` before using this feature in customer production accounts.
