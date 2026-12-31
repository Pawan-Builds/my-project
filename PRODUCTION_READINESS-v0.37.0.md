# BYOC production readiness — v0.37.0

## What this release closes

This release adds recurring supply-chain checks and an explicit security promotion gate. It does not claim that BYOC has completed a third-party security assessment or that its production infrastructure has been independently certified.

## Required automated gates

- [ ] Run `make test-release-v037` on the release host and in GitHub Actions.
- [ ] Require every backend service test suite, Ruff, compileall and dashboard production build.
- [ ] Require all service PostgreSQL migrations/integration checks against disposable PostgreSQL 16 and run the real restore drill from the v0.35 backup process.
- [ ] Run `docker compose config --quiet`, build every service image, inspect runtime restrictions and complete the Trivy filesystem and image scans.
- [ ] Review `pip-audit`, `npm audit`, Gitleaks, Trivy and SBOM artifacts; remediate or formally time-limit each finding.
- [ ] Archive CycloneDX SBOMs and scan evidence with release/commit identity and retention controls.
- [ ] Validate Terraform modules using the pinned provider lock files and approved cloud acceptance environments.

## Required live operations gates

- [ ] Deploy Prometheus/Alertmanager/Grafana (or an approved managed equivalent) in a private production network.
- [ ] Configure authenticated per-replica scrapes for all nine API services. Do not scrape only a load-balanced service VIP when middleware counters are process-local.
- [ ] Store `BYOC_METRICS_TOKEN`, Grafana credentials and alert webhook secrets in the production secret manager; execute rotation and revocation drills.
- [ ] Send a real test alert through Alertmanager and confirm the on-call owner receives and acknowledges it.
- [ ] Assign incident commander, operations and communications roles; run a tabletop for tenant isolation, credential compromise, failed deployment and restore scenarios.
- [ ] Set production SLO thresholds and error-budget policy based on observed traffic before making contractual uptime claims.

## Required independent security gate

- [ ] Enable GitHub private vulnerability reporting.
- [ ] Apply `main` branch rulesets: pull request required, at least one independent reviewer, required status checks, no force-push or branch deletion, protected deployment environments and least-privilege workflow permissions.
- [ ] Configure CODEOWNERS with actual maintainer/security team identities for workflow, authentication/JWT, worker, infrastructure and backup changes.
- [ ] Commission an independent assessor to cover the exact scope in `docs/security/production-security-assessment-v037.md`.
- [ ] Remediate and independently retest every Critical/High finding.
- [ ] Obtain the original report PDF, signed JSON envelope and trusted Ed25519 public key out-of-band from the assessor.
- [ ] Run `make production-go-live-gate-v037` with the evidence paths and `BYOC_PENTEST_PUBLIC_KEY_B64` configured.

## Release decision

Do not onboard unrestricted production customers until the required automated gates, live operational checks, repository protections and independent security evidence are complete. Exceptions require a named approver, expiry, compensating control and retained evidence. This checklist is intentionally fail-closed; it must not be marked complete by passing only unit tests.
