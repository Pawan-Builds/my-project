# v0.37.0 — Supply-chain security and production security gate

- Added complete-history Gitleaks scanning and Trivy filesystem vulnerability, infrastructure-misconfiguration and secret scanning.
- Added Python dependency auditing and locked dashboard npm auditing.
- Added Docker Compose image build, High/Critical vulnerability scan and CycloneDX SBOM generation keyed to immutable local image IDs.
- Removed suppression of unfixed High/Critical image findings.
- Pinned third-party Actions to full 40-character commit SHAs in all 12 GitHub workflow files.
- Expanded Dependabot coverage for every service's Python and Docker dependencies, dashboard npm dependencies, GitHub Actions and all managed Terraform roots.
- Added signed independent penetration-test evidence verification using Ed25519, PDF SHA-256, complete scope, evidence freshness/expiry, retest attestation and zero open Critical/High findings.
