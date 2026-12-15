# BYOC project readiness and launch roadmap

**Assessment baseline:** v0.19.0 implementation and the founder-approved architecture specification dated 9 December 2026. This is a planning assessment from the versioned patch artifacts and specification, not an audit of the live cloud accounts, production domain, complete Git repository, customer pipeline, legal entity or operating team.

## 1. Capability delivered across the version sequence

| Release | Main capability evidenced by release artifacts |
|---|---|
| v0.1.0–v0.2.0 | Initial BYOC platform starter and foundation |
| v0.3.0 | Console navigation |
| v0.4.0–v0.5.x | GitHub integration, build pipeline and authentication/outbox fixes |
| v0.6.0 | Application deployment engine |
| v0.7.0–v0.8.0 | Infrastructure discovery and adoption |
| v0.9.0–v0.10.0 | Provisioning foundation and reliability work |
| v0.11.0 | Customer-controlled deployment modes |
| v0.12.0 | Application delivery integration |
| v0.13.0 | Architecture studio and cost estimation |
| v0.14.0 | FinOps, budgeting and cost optimization |
| v0.15.0 | Azure provisioning support |
| v0.16.0 | Google Cloud provisioning support |
| v0.17.0 | Governance, drift detection and approval-gated remediation proposals |
| v0.18.0 | Continuous compliance monitoring and posture findings |
| v0.19.0 | Tamper-evident audit hash chain and evidence export |

This represents substantial engineering breadth. It does not, by itself, prove that every provider/runtime combination is supported, every journey is stable under production load, or the target microservice boundaries are independently releasable.

## 2. Directional progress estimate

The percentages below are deliberately approximate. They are founder-planning estimates, not measured code-coverage or release-quality metrics.

| Dimension | Directional estimate | Meaning |
|---|---:|---|
| Initial product capability implementation | 65–70% | Most major MVP feature areas have at least an implementation slice; several are not yet independently production-qualified. |
| Production engineering hardening | 40–50% | A substantial service-level test foundation exists, but the live database, multi-replica, provider, security and recovery gates remain. |
| Private design-partner pilot readiness | 40–55% | Plausible next destination after a narrow vertical-slice and operational gates; not yet proven from the available evidence. |
| Public paid-launch readiness | 25–40% | Commercial operations, security assurance, support, billing, reliability evidence and onboarding still need deliberate completion. |
| Website/dashboard readiness | 45–60% | There are multiple console workflows, but a full locked frontend build, browser E2E, accessibility/content review and production hosting verification were not available for this assessment. |

Do not add these percentages together or treat them as objective measurements. A startup can have a broad feature set and still be far from a safe commercial launch.

## 3. What appears to be implemented

- Core BYOC customer-owned account approach and organization-scoped workflows.
- AWS, Azure and GCP provisioning adapters/templates across successive releases.
- Terraform plan/apply lifecycle, hash-bound approval, worker execution, recovery/reliability work and customer-controlled export/Git paths.
- GitHub integration, build/deployment-related services and application delivery workflows.
- Architecture design, cost estimate and FinOps/budgeting surfaces.
- Infrastructure discovery/adoption, governance policy, drift assessment and manually approved remediation proposals.
- Scheduled compliance checks, posture history and findings for BYOC-managed stack scope.
- Provisioning audit history, with v0.19 hash chaining and bounded evidence export.

These are implementation areas, not an assertion that the whole system has completed end-to-end production acceptance.

## 4. Main remaining launch blockers

### A. Customer validation and positioning

The architecture specification sets a phase-0 exit criterion of 5–10 credible design partners (or equivalent evidence of a focused, urgent use case), initial pricing hypotheses and a defined pilot scope. No evidence of completed customer interviews, signed design partners, conversion, willingness to pay or selected initial vertical was provided in the patch history. Choose one initial customer profile and one repeatable problem before broadening the supported matrix.

### B. End-to-end reliability

Demonstrate one complete customer journey in staging and then in a controlled pilot: signup/authentication → organization → connect customer cloud account → verify read-only identity → choose supported architecture → estimate cost → generate plan → review and approve exact plan → provision → verify → deliver application → health-check → rollback → monitor drift/compliance → export or disconnect. Run this journey for each provider/runtime pair that will be advertised.

### C. Cloud safety and worker isolation

Prove least-privilege IAM for AWS/Azure/GCP; short-lived identity and revocation; isolated Terraform/build workers; no secret leakage; SSRF and command-injection protections; resource quotas; state locking; approval freshness; cancellation/timeout cleanup; and partial-failure reconciliation. Use disposable customer-owned test accounts, never unreviewed production accounts.

### D. Platform architecture and operations

The target architecture names Edge/BFF, Identity/Tenant, Cloud Connection, Architecture, Cost Estimation, Provisioning, Application Delivery, Inventory/Operations, Billing/Entitlements, Audit and Notification domains. The available releases show several of these areas, but do not prove all are independently buildable/releasable with service-owned data, DB roles, migration ownership and isolated pipelines. The specification also calls for durable workflow orchestration, an event broker/outbox, OpenTelemetry, service SLOs and a production hosting/network topology. Resolve the remaining architecture decisions with ADRs before calling the platform production-ready.

### E. Commercial readiness

The presence of entitlements and FinOps code is not proof of a commercial billing system. Confirm subscription lifecycle, payment-provider integration, invoices/receipts, usage metering, plan changes, cancellation/refunds, taxes, accounting reconciliation and support ownership. Complete terms of service, privacy policy, data-processing terms, BYOC shared-responsibility language, acceptable-use policy, incident notification commitments and appropriate legal/tax review for the markets served.

### F. Security and recovery

Complete independent penetration/application security review, dependency and container image scanning, SBOM/provenance, secret rotation, KMS key ownership, WAF/rate-limits, tenant-isolation testing across APIs/workers/logs/artifacts/exports, database backup restore, Terraform state recovery, workflow replay/reconciliation, and incident-response exercises. Define RTO/RPO from measured restore exercises; do not publish an SLA before evidence and staffing support it.

### G. Website/dashboard

Run the real repository's locked `npm ci`, lint, type-check and production build. Then test login/session refresh, organization switching, every console route, role-based controls, empty/error/loading states, file downloads and mobile/responsive behavior in real browsers. Review accessibility, copy, privacy notices, terms, pricing, contact/support, documentation and SEO. Verify production domain, DNS, TLS, CDN/WAF, CSP/security headers, analytics consent, error monitoring, uptime checks and deployment rollback. The versioned patch archives are incremental overlays and did not include the complete frontend root package/lockfile in the reconstructed build workspace, so a full website build could not be certified here.

## 5. Recommended launch sequence

1. **Staging hardening:** finish database migrations/restore, multi-worker race tests, provider sandbox journeys, security tests and dashboard build/E2E.
2. **Design-partner pilot:** onboard a small number of customers with one clearly published supported architecture per chosen provider/runtime; manual approval for every production mutation; written support boundaries and incident ownership.
3. **Closed beta:** fix issues from real customer use, validate cost assumptions against actual bills, exercise support/on-call, verify data deletion/export and backup restore, and measure workflow success/queue age/monitoring freshness.
4. **Paid launch:** only after payment/billing, legal, security, support, reliability and commercial onboarding gates pass. Publish a narrow compatibility matrix and avoid claiming unsupported cloud services or regulatory certification.

## 6. Suggested next engineering priorities after v0.19

- **v0.20 candidate — billing and usage metering:** close commercial gaps with subscription lifecycle, metered platform usage, invoices/ledger references and idempotent payment-provider callbacks.
- In parallel, prepare a separate **production assurance track**: external audit-head anchoring/WORM retention, independent security review, PostgreSQL multi-writer validation, observability/alerts, recovery drills and customer support runbooks.
- Avoid expanding the cloud/runtime matrix until the existing advertised combinations have repeatable integration and rollback evidence.

## 7. Go/no-go statement

The project looks like a late-MVP engineering effort with a broad feature foundation, not a finished SaaS launch. It is reasonable to move toward a tightly controlled design-partner pilot after the staging gates pass. It is not responsible to describe it as ready for unrestricted public or paid production launch based only on passing service tests and version completion.
