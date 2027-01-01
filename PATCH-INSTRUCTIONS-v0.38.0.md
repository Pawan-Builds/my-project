# Apply BYOC v0.38.0 — FinOps provider connectors

## Baseline

Apply this release on top of the v0.37.0 source tree after the v0.36.0 and v0.37.0 patches have been applied. Do not apply it to an older release or a tree with uncommitted local changes.

## 1. Back up and create a clean checkpoint

From the repository root:

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.38.0"
```

Do not stage local `.env`, cloud credentials, tokens or generated cost export JSON. Keep those files out of Git.

## 2. Apply exactly one artifact

Use the standalone patch:

```bash
git apply --check byoc-v0.38.0-finops-connectors.patch
git apply byoc-v0.38.0-finops-connectors.patch
```

Or extract the ZIP overlay from the repository root (do not also apply the patch):

```bash
unzip -o byoc-v0.38.0-finops-connectors.zip -d .
```

## 3. Run release checks

Activate the project's existing virtual environment, then run:

```bash
make test-finops-connectors-v038
python -m pytest -q scripts/tests
ruff check services packages scripts
python -m compileall -q services packages scripts
git diff --check
```

After the existing v0.37 release prerequisites are available, run the full gate:

```bash
make test-release-v038
```

The full gate is expected to include the prior v0.37 release requirements. Do not bypass them to make a release appear green.

For the dashboard, install dependencies using the repository's lockfile and then run:

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
```

## 4. Configure and use customer-controlled exporters

AWS (existing helper):

```bash
aws sso login --profile byoc-admin
python scripts/export-aws-cost-explorer.py --profile byoc-admin --days 30 --output byoc-aws-daily-spend.json
```

Azure:

```bash
az login
python scripts/export-azure-cost-management-v038.py \
  --subscription-id "$AZURE_SUBSCRIPTION_ID" --days 30 \
  --output byoc-azure-daily-spend.json
```

Google Cloud:

```bash
gcloud auth application-default login
python scripts/export-gcp-billing-bigquery-v038.py \
  --billing-project-id "$GCP_BILLING_PROJECT_ID" \
  --table "$GCP_BILLING_TABLE" \
  --billing-account-id "$GCP_BILLING_ACCOUNT_ID" \
  --days 30 --output byoc-gcp-daily-spend.json
```

Validate an export before sending it:

```bash
python scripts/import-finops-spend-v038.py \
  --input byoc-azure-daily-spend.json --org-id "$BYOC_ORG_ID" \
  --api-base-url "$BYOC_FINOPS_API_BASE_URL" --dry-run
```

Then set a fresh Keycloak access token in `BYOC_FINOPS_API_TOKEN` (never in command-line arguments), and run the same command without `--dry-run`. Unset the token when finished.

Read `docs/operations/finops-provider-import-v038.md` before granting cloud permissions or importing any real customer data. Use read-only provider roles and a staging BYOC workspace first.

## 5. Important production boundaries

The collectors are operator-run or externally scheduled; they do not install a background billing-sync daemon or store cloud credentials in BYOC. Each exporter preserves its provider metric and original currency. This is not invoice-final accounting, currency conversion, tax reconciliation or automatic infrastructure optimization. A provider connector should not be enabled for a customer until its identity, scope, billing metric and totals are reconciled in that customer's staging environment.
