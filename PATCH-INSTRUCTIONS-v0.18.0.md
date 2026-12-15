# BYOC Platform v0.18.0 — Continuous Compliance Monitoring

This is an incremental overlay for your already-tested v0.17.0 `Startup.v2/startupV2` repository. It adds scheduled compliance assessments and a dashboard. It does not replace the repository or change existing provisioning templates.

## 1. Checkpoint v0.17.0

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.18.0"
```

Keep `.env`, provider credentials, Terraform state, saved plans, Docker volumes and customer data out of Git.

## 2. Extract into the existing repository root

Linux / WSL / Git Bash:

```bash
unzip -o ~/Downloads/byoc-compliance-monitoring-patch-v0.18.0.zip -d .
```

Windows PowerShell:

```powershell
Expand-Archive -Force .\byoc-compliance-monitoring-patch-v0.18.0.zip .
```

Do not replace `.env`, delete Docker volumes, reset PostgreSQL, or remove customer Terraform state. The archive is an additive patch overlay.

## 3. Back up and migrate the provisioning database

Start PostgreSQL and take a database backup using your normal `pg_dump`/backup procedure before migration. Then run:

```bash
docker compose up -d postgres
make migrate-provisioning-v018
```

The Make target replays the existing additive provisioning migrations through 0007. The new migration is `services/provisioning-service/migrations/0007_compliance_monitoring.sql`.

For production, keep `PROVISIONING_AUTO_CREATE_SCHEMA=false` and apply versioned migrations out of band before deploying the new API/worker image.

## 4. Run tests

```bash
source .venv/bin/activate
make test-compliance
make test-provisioning
make test
```

`test-provisioning` runs the full provisioning-service suite, including AWS, Azure, GCP, governance and compliance regression tests. Run the other service targets individually if your CI time limit prevents one long aggregate run.

## 5. Validate and build the dashboard

```bash
docker compose config --quiet

cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..
```

Then deploy/restart the API, worker and dashboard:

```bash
docker compose up --build -d provisioning-service provisioning-worker dashboard
```

Verify:

```bash
docker compose ps -a
curl -fsS http://localhost:8009/health
curl -fsS http://localhost:8009/ready
docker compose logs --tail=150 provisioning-service provisioning-worker
```

The provisioning service should report version `0.18.0`.

## 6. Enable monitoring safely

1. Open `http://localhost:3000/console/compliance`.
2. Select a managed stack. Confirm its cloud target is verified and the stack is deployed before expecting a refresh-only drift check.
3. Run one on-demand assessment first and inspect the rule results.
4. For a stack you want monitored, choose an interval between 15 and 10,080 minutes and enable continuous monitoring. The first assessment is scheduled immediately.
5. Review findings. Acknowledgement records review only; it does not change infrastructure.
6. Pause the monitor during a maintenance window when appropriate. A job queued before pausing may still finish.

## API

- `GET /v1/organizations/{org_id}/governance/compliance/rules`
- `GET /v1/organizations/{org_id}/governance/compliance/monitors`
- `POST /v1/organizations/{org_id}/governance/compliance/monitors` (owner/admin)
- `PUT /v1/organizations/{org_id}/governance/compliance/monitors/{monitor_id}` (owner/admin)
- `POST /v1/organizations/{org_id}/governance/compliance/assessments` with `Idempotency-Key`
- `GET /v1/organizations/{org_id}/governance/compliance/assessments`
- `GET /v1/organizations/{org_id}/governance/compliance/assessments/{assessment_id}`
- `POST /v1/organizations/{org_id}/governance/compliance/findings/{finding_id}/acknowledge`
- `GET /v1/organizations/{org_id}/governance/compliance/posture`

## Scope and rollback

Compliance checks cover BYOC-managed stack metadata and Terraform refresh-only drift. This is not a full cloud-native CSPM scanner or regulatory certification. Assessment jobs do not run `terraform apply` or mutate cloud resources. No automatic remediation is included.

Migration 0007 is additive. To roll back the application release, restore the v0.17.0 application images/source and dashboard while retaining the additive database tables. Do not drop the v0.18 tables as part of an application rollback; take and verify a backup before any schema cleanup.

Review `docs/provisioning/compliance-v0.18.md` and `PRODUCTION_READINESS-v0.18.0.md` before enabling monitors for customer production stacks.
