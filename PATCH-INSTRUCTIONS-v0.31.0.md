# Apply BYOC v0.31.0

Base release: v0.30.0. No database migration.

1. Apply and verify v0.30 in a dedicated staging cluster first. Keep the worker on `APP_ENV=staging`; customer cloud applies must remain disabled until this release is tested.
2. Create a release branch from v0.30 and run `git apply --check byoc-v0.31.0-cilium-egress.patch` before applying it.
3. Install Cilium with FQDN policy/DNS proxy support. Confirm only trusted kube-dns is allowed to resolve names for execution pods. Apply `provisioning-execution-egress-v031.yaml` after reviewing every hostname against the providers/modules in use.
4. Apply the updated `provisioning-execution-v030.yaml` RBAC and `provisioning-execution-secrets-v031.yaml` janitor resources. Merge the API-server audit-policy excerpt into the existing policy; do not replace the whole cluster audit policy.
5. Set `PROVISIONING_EXECUTION_EGRESS_POLICY=cilium_fqdn` on the provisioning worker only. Keep all three security-attestation flags false until KMS-backed Secret encryption, workspace encryption and Secret audit-body redaction are independently verified. Set them true only with evidence and change approval.
6. Run `make test-execution-security-v031`, `make validate-execution-manifests-v031`, then `make test-release-v031` with the disposable PostgreSQL test database required by v0.28 configured. Run Ruff, Python compileall, Terraform validation, dashboard checks, Compose build and runtime smoke in CI.
7. In staging, prove allowed and denied FQDN behavior with Cilium verdicts, DNS-proxy operation, cluster-wide policy overlap rejection, credential revocation/expiry, job crash cleanup, workspace janitor lock behavior and end-to-end AWS/Azure/GCP plan/apply/reconcile.
8. Only after the full acceptance matrix, independent security review, observability/recovery runbooks and change approval should the platform team consider enabling production. Keep a rapid provisioning-disable switch and reconciliation path available.

The Cilium manifest has a deliberately bounded hostname list. If a provider or Terraform module needs another endpoint, assess it, add an exact rule and regression test, and review it before deployment. Do not use CIDRs, `world`, all-entities or unrestricted egress as a workaround.
