# BYOC v0.22.1 — Production readiness assessment

## What this release corrects

1. The v0.22.0 release added a catalogue test contract without updating the underlying catalogue data. The old `catalog-sample` and `planned` maturity values and absent `capability_note` caused `test_catalog_maturity_never_claims_unqualified_implementation` to fail. All eight entries now have valid `reference` or `limited` maturity and a specific limitation note.
2. The catalogue validates IDs, categories, maturity and notes at import time. Catalogue reads return deep copies so an API caller cannot mutate the global in-process catalogue.
3. The Clusters & Environments route no longer serves a retired page that claimed its connector APIs were unavailable. It redirects to the existing live Infrastructure workflow, which provides cloud connections, customer-side agent enrollment, discovery runs, inventory and adoption capability information.
4. The AI Agents page no longer presents mock cards as operational agents. It describes the deterministic Advisor and customer-side discovery agent workflows as available, and marks autonomous AI agents and MCP as not shipped.
5. The product-surface check now validates the actual available workflow and honest not-shipped boundary.
6. A read-only acceptance runner and a customer evidence runbook provide a repeatable route from local test pass to staging/customer proof.

## Security and safety properties

- Acceptance runner uses GET requests only; it does not create, update, delete, provision, deploy, scan, charge or mutate customer resources.
- OIDC token is read from `BYOC_ACCEPTANCE_TOKEN`; it is never printed or included in the JSON report.
- Free-plan `402`/`403` responses on premium read surfaces are reported as `GATED`; they are not reported as feature success.
- `--require-paid` requires premium read endpoints to return 200 and billing to report a non-Free plan with `active` or `trialing` status.
- Cloud discovery remains customer-approved and read-only; provisioning and Terraform apply remain separate approval-controlled workflows.

## Release blockers still requiring staging proof

- Run `npm ci`, full TypeScript type-check, lint and Next.js production build from the actual lockfile.
- Run `make test-release-v0221` and require a clean zero exit code.
- Start the complete Docker stack and run the acceptance preflight against every deployed service.
- Run Free and paid customer acceptance with dedicated test organizations and OIDC identities.
- Verify tenant isolation with two independent organizations and member roles.
- Run AWS, Azure and GCP discovery against disposable accounts with least-privilege roles and reconcile returned inventory against provider consoles.
- Run only supported provisioning templates in disposable cloud accounts; inspect plan, approval, state backend, apply result and cleanup.
- Verify GitHub App permissions, signed webhooks, event deduplication and repository revocation.
- Verify a real BuildKit/mTLS build, scan, SBOM and registry digest; a `SIMULATED` pipeline is not a build.
- Enroll a customer-side agent through public HTTPS and verify heartbeat, job lease, result and revocation.
- Reconcile FinOps totals to a known provider billing export.
- Verify compliance findings, audit-chain integrity and evidence-export checksums.
- Run Stripe test checkout, webhook signature/replay, renewal, cancellation and entitlement reconciliation.
- Complete database backup/restore, monitoring/alerting and incident-response exercises.

## Product boundaries that remain intentionally not shipped

Autonomous AI agents/MCP, self-service SAML/SCIM, personal API tokens, Helm/OCI and air-gapped installation, built-in email/Slack delivery, and a signed standalone customer-agent installer remain outside this release. The UI and capability matrix must continue to state this accurately until implemented and accepted.

## Release decision

This is a corrective product-contract and acceptance-tooling release. It is suitable for staging validation after the patch is installed. It is not a production certification or permission to enable all provider, BuildKit, deployment-agent or payment capabilities without the above evidence.
