# v0.29.0 production-readiness assessment

## What this release improves

- Terraform and provider-plugin descendants inherit Linux `no_new_privs` and finite CPU-time, file-size, open-file, process-count and core-dump limits.
- Terraform output is written to a private temporary file, capped, and never copied into the provisioning database.
- Timeouts and output-limit breaches kill the entire Terraform process group.
- Terraform temporary workspaces are created under a worker-owned, symlink-free root with mode `0700`; cleanup failures are no longer silently ignored.
- Terraform receives a fixed `PATH`, a non-writable verified executable and the provider-specific short-lived credentials already produced by the existing AWS STS/Azure WIF/GCP WIF flows.

## Security boundary and remaining gap

These controls are **not per-job isolation**. Terraform and provider plugins still execute in the provisioning-worker container and share its kernel, network namespace, filesystem view and mounted identity configuration. The Docker worker policy remains a container-level defense in depth only.

Before running customer-supplied Terraform, third-party provisioners, arbitrary build scripts or other untrusted code, add a dedicated execution runtime using a VM/microVM or an equivalently strong isolated sandbox with:

1. one disposable execution environment per job;
2. no access to the API/worker database credentials, internal service key, control-plane filesystem or unrelated tenant data;
3. short-lived, per-job cloud credentials delivered only to that runtime;
4. destination allowlisted egress for provider APIs, state backends and a controlled provider mirror/registry;
5. immutable, checksum-verified Terraform/provider toolchain and a controlled artifact handoff;
6. enforced CPU, memory, PID, disk, wall-clock and output quotas;
7. cleanup and audit evidence for workspace, credentials and artifacts.

The existing fixed-template model reduces the amount of user-controlled execution, but it does not make a provider plugin a trusted isolation boundary. Production infrastructure must also apply network egress policies at the host/orchestrator layer; this patch does not create a firewall or egress proxy.

## Release blockers still to close

- Real PostgreSQL migration 0009 and lease-fencing integration test against a disposable PostgreSQL 16 database.
- Dedicated per-job execution runtime and network egress allowlisting before supporting arbitrary/customer-supplied code.
- External security review, threat-model review and penetration testing.
- Tested backup/restore and disaster-recovery exercises for PostgreSQL, customer state backends, encryption keys and audit evidence.
- Live AWS staging apply/rollback/reconciliation plus Azure/GCP staging acceptance for the enabled providers.
- Production IAM least-privilege review, credential rotation and customer-by-customer trust onboarding.
- Razorpay live-mode/payment reconciliation, GST invoices/refunds/tax review, terms/privacy/DPA and operational support readiness.
- Monitoring, alerting, incident response, on-call ownership, rate limits and abuse controls.

Do not treat `make test-release-v029` or the local Compose smoke test as a production certification.
