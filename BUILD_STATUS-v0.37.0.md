# BYOC v0.37.0 build status

## Implemented

- Full-history secret scanning with Gitleaks.
- Trivy filesystem scanning for High/Critical vulnerabilities, infrastructure misconfiguration and secrets, with JSON report artifact retention.
- `pip-audit` for every service runtime/development requirements file and root development requirements.
- `npm audit` for the dashboard lockfile.
- Compose image pull/build, High/Critical image vulnerability scan and CycloneDX SBOM generation against immutable local image IDs.
- No `--ignore-unfixed` suppression in the High/Critical image gate.
- Full commit-SHA pins for external Actions across all 12 workflow files.
- Dependabot coverage for all service Python/Docker dependency roots, dashboard npm, Terraform roots and GitHub Actions.
- Ed25519 evidence verifier for a separately trusted independent penetration-test assessor, original PDF checksum, scope, time validity, retest attestation and zero open Critical/High findings.

## Validation in this authoring environment

- `scripts/tests`: **146 passed**, including security-evidence and supply-chain validator regressions.
- `packages/platform-common/tests`: **16 passed**.
- Backend service suites: **353 passed**, plus one existing PostgreSQL-only integration test skipped because a dedicated PostgreSQL test database was not configured.
- Ruff, Python compileall, shell syntax, workflow/Compose/Dependabot YAML parsing and `git diff --check`: passed.
- `scripts/validate_security_workflow_v037.py`: passed; confirmed all external Actions in all 12 workflows use full 40-character commit SHAs and Dependabot covers every declared service Docker/Python, npm and Terraform dependency root.
- Trivy download checksum is pinned and verified by the script at execution time; the scanner itself was not executed here.

## Not validated in this authoring environment

- Docker Compose build and Trivy image scan/SBOM generation: Docker CLI/daemon unavailable.
- Live Gitleaks, Trivy, pip-audit and npm audit results in GitHub-hosted CI; these require a network-enabled runner and must review real findings.
- Terraform CLI formatting/validation after the action pin updates; Terraform CLI unavailable here.
- Actual independent penetration test and signed assessor report; none was fabricated or included.
- GitHub main-branch rulesets, CODEOWNERS approval, protected deployment environments and private vulnerability reporting; these are repository settings that must be configured by an authorized repository administrator.

`make production-go-live-gate-v037` deliberately requires a signed, fresh, independently verifiable penetration-test report with the required scope, independent retests and zero open Critical/High findings. Passing unit tests or scanners alone does not certify production readiness.
