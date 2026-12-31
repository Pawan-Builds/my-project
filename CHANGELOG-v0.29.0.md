# BYOC v0.29.0 — Terraform child-process containment

- Added a Linux pre-exec wrapper for Terraform and provider plugins. The wrapper applies `no_new_privs`, CPU-time, file-size, open-file, process-count and core-dump limits before `execve`.
- Bounded Terraform stdout/stderr capture to a private temporary file and terminated the entire process group on timeout or output-limit breach.
- Unified drift-scan Terraform invocation with the same bounded runner and preserved Terraform's documented detailed exit code `2` for detected drift.
- Created per-job workspaces under an owner-verified, symlink-free root with owner-only permissions; cleanup failures now surface as explicit execution failures.
- Removed inherited host `PATH` from the Terraform process environment, use a fixed executable search path and reject writable/untrusted Terraform binaries.
- Added configurable, bounded process limits and included them in the provisioning-worker Compose environment.
- No database migration, API contract change, plan-approval change, pricing change or cloud-resource mutation is introduced.
- This is process-level defense in depth within the existing worker container. It does not implement per-job VM/microVM isolation, network egress allowlisting, or protection against a compromised provider plugin accessing other data already mounted in the worker.
