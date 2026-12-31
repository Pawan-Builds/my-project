# BYOC v0.36.0 + v0.37.0 implementation instructions

## Baseline

This patch is based on the tested v0.35 source tree. Keep the existing `.env`, databases, Docker volumes, Terraform state, Kubernetes secrets and cloud credentials. Do not extract this patch over a different project version without first checking the base.

## 1. Back up and inspect

```bash
git status --short
git add -A
git commit -m "Backup before BYOC v0.36-v0.37"
```

## 2. Apply the implementation

Extract `byoc-v0.36-v0.37-implementation.zip` into the repository root. It contains the changed source files at their original project-relative paths. Alternatively apply the standalone patch, but do not do both:

```bash
git apply --check /path/to/byoc-v0.36-v0.37-implementation.patch
git apply /path/to/byoc-v0.36-v0.37-implementation.patch
```

## 3. Local validation

```bash
source .venv/bin/activate
ruff check services packages scripts
python -m compileall -q services packages scripts
python -m pytest -q packages/platform-common/tests scripts/tests
python scripts/validate_observability_config_v036.py
python scripts/validate_security_workflow_v037.py
bash -n scripts/scan_compose_images_v037.sh
git diff --check
```

Run the full project target with Docker Compose and Terraform installed:

```bash
make test-release-v037
```

The aggregate target includes the v0.35 and v0.34 regression gates. The PostgreSQL migration integration test requires a dedicated disposable PostgreSQL instance. Do not point its admin URL at production.

## 4. Prepare optional observability

Set independent strong values for `BYOC_METRICS_TOKEN` (at least 32 characters), `GRAFANA_ADMIN_PASSWORD` (at least 24 characters), `BYOC_ALERT_WEBHOOK_URL` (HTTPS) and `BYOC_RUNBOOK_BASE_URL` (HTTPS) in the secret manager or protected `.env` on the deployment host. Never commit generated files under `secrets/`.

```bash
python scripts/prepare_observability_v036.py
python scripts/validate_observability_config_v036.py
make up-observability-v036
```

By default, Prometheus and Grafana bind to localhost. Keep them private. In Kubernetes, mount the same dedicated metrics token into each API replica and scrape per replica, not only through a service VIP. Test the actual alert webhook and execute the documented rotation procedure before enabling paging.

## 5. Run supply-chain scans

```bash
make validate-security-workflow-v037
make scan-compose-images-v037
```

The image scan downloads the pinned Trivy release, verifies its SHA-256, pulls upstream images, builds local Compose images, scans immutable local image IDs for all High/Critical vulnerabilities, and writes CycloneDX SBOMs under `artifacts/security/`. Do not bypass findings by restoring `--ignore-unfixed`.

GitHub Actions runs the full-history secret scan, Trivy filesystem scan, `pip-audit`, `npm audit`, image scan and SBOM generation. Review every artifact and fail the release on unresolved High/Critical findings.

## 6. Complete the independent assessment gate

Obtain the Ed25519 public key out-of-band from the independent assessor, along with the signed JSON evidence envelope and original PDF. Store the key in the protected environment as `BYOC_PENTEST_PUBLIC_KEY_B64`; do not fabricate or hand-edit signed evidence.

```bash
export BYOC_PENTEST_PUBLIC_KEY_B64='<trusted-assessor-public-key-base64>'
make production-go-live-gate-v037 \
  BYOC_PENTEST_EVIDENCE=/secure/evidence/byoc-pentest.json \
  BYOC_PENTEST_REPORT_PDF=/secure/evidence/byoc-pentest-report.pdf
```

The target intentionally fails until the signed evidence passes signature, scope, report hash, freshness, expiry, independence, retest and zero open Critical/High checks.

## 7. Configure GitHub repository protections

Follow `PRODUCTION_READINESS-v0.37.0.md` and `docs/security/production-security-assessment-v037.md` for rulesets, reviewers, CODEOWNERS identities, protected environments, private vulnerability reporting and external security review. These settings cannot be applied by a source patch alone.

## Important

No database migration is introduced in v0.36/v0.37. The optional observability Compose stack is not a high-availability production monitoring platform. Do not advertise production certification until hosted scans, cloud/cluster acceptance, real alert delivery, incident tabletop and independent security assessment evidence have been reviewed and approved.
