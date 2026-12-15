# BYOC Platform v0.11.0 — Customer Deployment Modes

This is an **incremental ZIP overlay** for the existing `Startup.v2/startupV2` repository after v0.10.0. It is not a replacement project or a full source archive. Extract it into the existing repository root. The patch contains only files added or changed for v0.11.0; it does not include `.env`, AWS credentials, GitHub App private keys, Terraform state, saved plan files, database contents, or Docker volumes.

## What v0.11.0 implements

This release completes the next roadmap step after managed provisioning: three customer execution modes with explicit ownership boundaries.

1. **BYOC managed execution** — the existing v0.9/v0.10 worker path remains available for the supported AWS templates and approval flow.
2. **Customer-owned source export** — generate and download a deterministic ZIP of the fixed, versioned Terraform template, customer-owned S3 backend example, example inputs, package manifest, and customer OIDC instructions. BYOC does not execute Terraform in this mode.
3. **Customer-owned GitHub PR** — create a source branch and PR in the organization's selected, connected GitHub repository using a short-lived GitHub App installation token. The generated PR workflows run a customer-owned OIDC plan job and a manually dispatched apply job protected by a GitHub `production` Environment.

Additional functionality:

- Organization-scoped delivery records, idempotency, history, package digest and audit events.
- Customer CI callbacks authenticated by a high-entropy per-delivery token; callback token hashes are stored for verification and encrypted ciphertext is stored for legitimate replay/setup retrieval.
- Per-delivery GitHub secret names to avoid callback secret collisions between stacks.
- Deterministic package output and SHA-256 integrity validation.
- Exact saved-plan artifact handoff: the apply workflow validates the successful same-repository PR plan run, requires the PR to be merged at the same head SHA, verifies the saved plan digest, waits for the protected GitHub Environment, and applies that saved plan. It does not silently create a new plan during apply.
- GitHub App installation tokens are read-only by default. PR creation requests only `contents:write` and `pull_requests:write` for that short-lived token.
- Tenant-scoped delivery APIs and additive PostgreSQL migration `0003_customer_delivery.sql`.

## Scope boundary

- Provider scope remains **AWS only**. Shipped Terraform templates remain `private_s3_bucket` and `private_ecr_repository` and are fixed/versioned. This release does not enable arbitrary HCL, Azure/GCP provisioning, updates, destroy, drift remediation, Kubernetes provisioning or customer application runtime deployment.
- A source export or opening a GitHub PR does not create or modify cloud resources. The customer owns the source repository, Terraform state bucket, AWS OIDC roles, GitHub Environment approval and apply authorization.
- A saved Terraform plan can contain sensitive values. The GitHub artifact is retained for one day, but users with artifact access may still download it. Restrict repository membership, Actions/artifact access and production Environment reviewers.
- Customer status callbacks are optional. A local `localhost` API URL is not reachable by GitHub-hosted runners; configure a publicly reachable HTTPS endpoint only after deploying the BYOC API behind TLS/WAF, otherwise leave callbacks unconfigured.
- This release is an implementation milestone, **not a production certification**. Live GitHub App and AWS OIDC tests, worker isolation, security, restore, operations and legal gates remain mandatory.

## 1. Checkpoint your v0.10.0 repository

From Ubuntu/WSL in your existing repository root:

```bash
git status --short
git add -A && git commit -m "checkpoint before BYOC v0.11.0 customer deployment modes"
```

If you are not using Git, make a complete copy of the project folder first. Keep `.env`, `.venv`, `node_modules`, `.git`, PostgreSQL data, Keycloak data and all existing source files.

## 2. Apply the ZIP in place

Copy `byoc-customer-deployment-modes-patch-v0.11.0.zip` to your WSL Downloads folder, then:

```bash
unzip -o ~/Downloads/byoc-customer-deployment-modes-patch-v0.11.0.zip -d .
```

Do not extract into a new project folder. Do not run `docker compose down -v`.

## 3. Keep `.env` and verify internal service wiring

Do **not** replace `.env` with `.env.example`. Preserve all v0.10 values and secrets. Verify these non-secret values exist (Compose already supplies the internal service URL):

```dotenv
GITHUB_INTEGRATION_URL=http://github-integration-service:8000
```

The provisioning service and GitHub integration service must use the same existing `INTERNAL_SERVICE_KEY` value. Do not paste that secret into GitHub or source control. Do not create AWS access keys for GitHub Actions; the generated customer workflows use AWS OIDC.

## 4. Update GitHub App permissions

In your GitHub App settings, ensure these permissions are granted:

- **Metadata:** Read-only (required by GitHub).
- **Contents:** Read and write (required to write the generated source branch).
- **Pull requests:** Read and write (required to create the pull request and inspect its state).

Do not add unrelated permissions. Save the permission change, then approve/reinstall/update the GitHub App installation for the organization and selected repository so the installation token can receive the new permissions. Existing GitHub read-only functions continue to request read-only installation tokens; only the PR-creation operation requests the two write scopes.

## 5. Apply the additive migration

Use the existing Python environment:

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Start PostgreSQL and apply all provisioning migrations in order. The combined target is idempotent and does not drop existing tables:

```bash
docker compose up -d postgres
make migrate-provisioning-v011
```

The target creates the provisioning database if missing and runs the v0.9 base schema, v0.10 verification migration, then the v0.11 delivery migration. For production set `APP_ENV=production` and `PROVISIONING_AUTO_CREATE_SCHEMA=false`; rehearse the migration against a restored production-like backup before deployment.

## 6. Run regression tests and local checks

```bash
PYTHONPATH="$PWD/packages/platform-common" make test
python -m compileall -q services/provisioning-service/app services/github-integration-service/app
```

For the dashboard:

```bash
cd web/dashboard
npm install
npm run lint
npm run build
cd ../..
```

The API/unit tests do not replace live GitHub App, AWS OIDC, Terraform or Docker integration tests.

## 7. Rebuild only affected services

```bash
docker compose config --quiet
docker compose up --build -d github-integration-service provisioning-service provisioning-worker dashboard
docker compose ps
docker compose logs --tail=150 github-integration-service provisioning-service provisioning-worker
```

Check:

- Provisioning API: `http://localhost:8009/health` and `http://localhost:8009/ready`
- GitHub API: `http://localhost:8005/health`
- Provisioning UI: `http://localhost:3000/console/provisioning`

## 8. Configure GitHub and customer OIDC

1. Connect the GitHub App through the existing Integrations page.
2. Select exactly one intended, non-archived repository for the organization.
3. Ensure the selected repository's default branch is protected and requires review for infrastructure changes.
4. In the Provisioning page, choose an existing stack and select **Create GitHub PR**. The API only permits a verified AWS target and one of the fixed templates.
5. Review the generated PR. No AWS resource changes when the PR is created.
6. In the repository, create customer-owned IAM OIDC plan and apply roles following the generated `CUSTOMER-OIDC.md`. The plan role trust subject is `repo:OWNER/REPOSITORY:pull_request`; the apply role trust subject is `repo:OWNER/REPOSITORY:environment:production`. Use the `sts.amazonaws.com` audience.
7. Limit the plan role to read-only resource inspection plus the required customer state-object and `.tflock` permissions. Scope the apply role to the exact fixed resource and the customer-owned state key. Review the IAM actions for the pinned Terraform/AWS provider version; do not grant administrator access.
8. Create repository variables `BYOC_PLAN_ROLE_ARN`, `BYOC_APPLY_ROLE_ARN`, and `BYOC_AWS_REGION`.
9. Create the GitHub Environment named `production`, configure required reviewers, restrict deployment branches, and prevent self-review where available.
10. The PR plan workflow runs on the same-repository PR and uploads a short-lived encrypted-by-GitHub-storage binary plan artifact for one day. Review the job summary and Terraform change summary; treat the artifact as sensitive.
11. After the PR is reviewed and merged, dispatch the generated apply workflow. Provide the successful PR plan run ID and exact PR head commit SHA. The workflow validates that the run is a successful same-repository PR plan for the same SHA, checks that the PR is merged at that SHA, verifies the artifact SHA-256 and applies the exact saved plan only after the protected Environment approval.

Never add AWS access keys to repository secrets. The GitHub workflows use GitHub's OIDC token to assume the customer-created AWS roles. Cloud resource charges remain billed directly by AWS to the customer account.

## 9. Optional BYOC delivery status callback

The UI returns a per-delivery callback token once the delivery is created. Save it as the repository secret named exactly `BYOC_STATUS_TOKEN_<DELIVERY_ID>` shown by the UI. Set repository variable `BYOC_STATUS_URL` to the publicly reachable HTTPS base URL of your deployed BYOC provisioning API. The workflow uses this token to report customer CI status. Never commit the token. For local development without a public HTTPS endpoint, leave the callback secret/variable unset; provisioning and GitHub workflows continue without callbacks.

## 10. Acceptance checklist

- Source export ZIP downloads and its SHA-256 header matches the stored delivery digest.
- Export contains only fixed Terraform source, examples, manifest and workflows; it contains no credentials, raw Terraform state or saved plan.
- Cross-tenant delivery reads/downloads are denied.
- GitHub PR is created only in the organization's selected, connected, non-archived repository.
- GitHub App's short-lived token receives only Contents/PR write plus metadata read for PR creation.
- Plan job is PR-only and cannot apply.
- Apply job requires a successful same-repository PR plan, merged PR, exact head SHA, artifact digest verification and protected Environment approval.
- Customer AWS permissions and state bucket/key are least-privilege and separately owned.
- Optional callback rejects incorrect tokens and stale/replayed status transitions.

## 11. Production gates and rollback

Before customer production use, complete live GitHub App install/permission tests, live AWS OIDC trust/permission tests for both roles, real Terraform init/plan/apply with the exact generated workflows, artifact access and retention review, tenant isolation and abuse tests, KMS encryption/key recovery, PostgreSQL backup/restore, per-job execution isolation and quotas, network egress restrictions, WAF/TLS/rate limits, observability/alerts/on-call/runbooks, billing-backed entitlements, legal/privacy/DPA and independent penetration testing. The local development entitlement flag is not production billing evidence.

To roll back, stop only the affected service containers and restore the source checkpoint. Do not delete the provisioning database, GitHub repository branches/PRs, Terraform state bucket or customer cloud resources as part of a code rollback. Review any customer-owned apply that may already have completed before reverting workflows.
