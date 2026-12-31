# Security policy

## Reporting a vulnerability

Do not disclose suspected vulnerabilities, credentials, customer data or exploit details in public issues. Use the repository's **Security → Advisories → Report a vulnerability** private reporting flow. If private vulnerability reporting is not enabled for this repository, contact the repository owner through an established private channel and ask them to enable it before sharing technical details.

Include the affected release/commit, impact, prerequisites, reproducibility steps and any relevant sanitized logs. Do not include real customer secrets, access tokens, private keys or production state files.

## Response expectations

The maintainers will acknowledge a credible report, assess scope and severity, coordinate a fix and a disclosure timeline with the reporter, and publish a security advisory when disclosure is appropriate. Fixes should be validated against tenant isolation, authorization and regression tests before release.

## Supported versions

Only the latest maintained `main` release is supported for security fixes. Operators should deploy the latest approved release and keep cloud agents and execution workers current.
