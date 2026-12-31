# BYOC production security and supply-chain gate — v0.37

## Automated checks added

The `security-supply-chain` GitHub Actions workflow runs on pull requests, pushes to `main`, a weekly schedule and manual dispatch. It performs:

1. Full-history Gitleaks secret detection.
2. Trivy filesystem vulnerability, infrastructure misconfiguration and secret scanning.
3. `pip-audit` over every service runtime and development requirements file plus root development requirements.
4. `npm audit` over the dashboard lockfile, failing on High/Critical dependency issues.
5. A fresh Docker Compose build followed by Trivy High/Critical vulnerability scans of every Compose image.
6. CycloneDX SBOM generation for the exact images that were scanned.
7. Workflow action SHA pinning and Dependabot coverage validation.

All external GitHub Actions in the new workflow are pinned to full commit SHAs. Keep those pins current through reviewed Dependabot updates; immutable pins prevent a tag move from changing executed workflow code, but they still need routine security updates.

## Production pen-test evidence is an external dependency

Automated scanning is not a penetration test. Before unrestricted production onboarding, commission an independent security assessor and require the following scope:

- Tenant isolation, object-level authorization and cross-workspace access.
- OIDC/JWT signature, issuer, audience, expiry, key rotation and session handling.
- API BOLA/IDOR, role enforcement and privilege escalation.
- GitHub webhook signature verification, replay handling and delivery idempotency.
- CI/CD secret exposure, malicious build input and worker isolation.
- AWS/Azure/GCP workload identity federation and least-privilege IAM boundaries.
- Terraform execution sandboxing, host escape, artifact integrity and egress controls.
- Kubernetes execution namespace, RBAC, runtime isolation and network egress controls.
- Backup encryption, retention, restore permissions and cross-tenant recovery isolation.

The assessor must issue a signed evidence envelope and the original PDF report. `scripts/verify_security_evidence_v037.py` verifies an Ed25519 signature, assessor independence attestation, report SHA-256, the complete scope list, assessment freshness (90 days), evidence expiry, independent retest attestation, and zero open Critical/High findings. The trusted public key must be obtained out-of-band from the assessor and stored in `BYOC_PENTEST_PUBLIC_KEY_B64`; never trust a public key delivered inside the evidence envelope itself.

The JSON envelope format is:

```json
{
  "payload": {
    "schema_version": 1,
    "target": "byoc-production",
    "engagement_id": "<assessor engagement reference>",
    "completed_at": "<timezone-aware ISO-8601>",
    "valid_until": "<timezone-aware ISO-8601, no more than 180 days after completion>",
    "assessor": {"name": "<name>", "organization": "<company>", "independent": true},
    "scope": ["<all required identifiers from REQUIRED_SCOPE>"],
    "report_sha256": "<lowercase SHA-256 of the original PDF>",
    "findings": {"critical_open": 0, "high_open": 0, "medium_open": 0, "low_open": 0},
    "retest_attested": true
  },
  "signature_b64": "<Ed25519 signature over canonical JSON payload>"
}
```

The canonical signed payload is UTF-8 JSON with keys sorted, separators `,` and `:`, and `ensure_ascii=false`. The assessor should provide the signature and a separately distributed raw 32-byte Ed25519 public key (base64-encoded for the environment variable). Do not edit or reserialize the assessor's evidence after signature.

Run the evidence check using the signed JSON and original PDF:

```bash
export BYOC_PENTEST_PUBLIC_KEY_B64='<trusted assessor public key in base64>'
make verify-security-evidence-v037 \
  BYOC_PENTEST_EVIDENCE=/secure/evidence/byoc-pentest.json \
  BYOC_PENTEST_REPORT_PDF=/secure/evidence/byoc-pentest-report.pdf
```

## Required GitHub repository settings

Configure branch protection / rulesets for `main` outside this code patch:

- Require pull requests and at least one independent code review.
- Require all `security-supply-chain` jobs and the full-platform release validation workflow.
- Require CODEOWNERS review for `.github/workflows/**`, `infra/**`, worker sandbox code, auth/JWT code and backup/restore code.
- Disable force pushes and branch deletion on `main`.
- Use least-privilege GitHub Actions token permissions and protect deployment environments with required reviewers.
- Enable private vulnerability reporting. For GitHub organizations, add the licensed Gitleaks action entitlement secret `GITLEAKS_LICENSE`; individual repositories do not require it.
- Keep cloud credentials out of CI; use OIDC federation and short-lived provider roles for any future deployment workflow.

## Human approval that cannot be automated

A successful scanner job does not approve a release by itself. Security owners must review newly discovered findings, approve exceptions with an expiry and compensating control, verify SBOM retention, review the assessor report and retests, and sign the production promotion record. A third-party penetration test, tabletop exercise, threat-model review, legal/privacy review and customer incident-notification process are external activities; this patch adds the controls and evidence validation but cannot perform those engagements for the company.
