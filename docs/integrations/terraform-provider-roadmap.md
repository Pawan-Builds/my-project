# BYOC Terraform provider — implementation plan

This will be a separate Go project after the platform's public API and lifecycle semantics stabilize.

## Goal

Let platform engineers declare BYOC platform objects in HCL and use normal `terraform plan`, review and apply workflows against the BYOC API.

## Provider contract proposal

Provider configuration:

- `endpoint` (optional; default SaaS API URL)
- `token` (sensitive; prefer environment/OIDC exchange, never commit)
- `organization_id` (derived/verified where possible; do not let it bypass authorization)

Candidate data sources:

- `byoc_catalog`
- `byoc_architecture`
- `byoc_project`
- `byoc_entitlement` (limited, non-sensitive fields)

Candidate resources:

- `byoc_project`
- `byoc_environment`
- `byoc_architecture`
- `byoc_preview_environment`
- `byoc_deployment_request` (creates a request/plan; does not bypass approval)
- `byoc_policy_binding`

## Required engineering

- Go and HashiCorp Terraform Plugin Framework.
- Stable API contracts and idempotency.
- Provider acceptance tests against an isolated test API.
- Importers and state upgrades for every resource that supports them.
- Semantic versioning, documentation generation, checksums/signatures and registry publishing.
- Never hide a managed apply behind an innocuous Terraform resource operation. The provider must preserve the platform's approval and policy lifecycle.

The provider is a separate product interface. The cloud providers and Helm provider still manage cloud/Kubernetes resources; the BYOC provider manages BYOC platform resources.
