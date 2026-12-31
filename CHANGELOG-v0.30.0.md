# Changelog — v0.30.0

- Added a Kubernetes Job execution backend that isolates each Terraform command in a disposable, tokenless pod using a configured gVisor/Kata RuntimeClass.
- Added private per-job workspace subPath mounts, separate worker-owned lock files, bounded resources/output/time, and explicit cleanup.
- Added one-shot Kubernetes Secret credential handoff for temporary AWS STS credentials, Azure OIDC and Google external-account WIF; rejected static/fallback credential sources.
- Reloaded the projected Kubernetes worker token on every API request to handle kubelet token rotation.
- Added staging cluster RBAC, namespace Pod Security, RuntimeClass, quota and PVC example manifests.
- Production provisioning deliberately remains blocked until v0.31 provides reviewed egress controls.
- No database migration is required.
