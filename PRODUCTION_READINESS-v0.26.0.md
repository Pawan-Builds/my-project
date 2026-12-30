# BYOC v0.26.0 — worker hardening and remaining production gates

## Delivered

The four long-running Compose background workers now have explicit non-root identity, read-only root filesystems, all Linux capabilities dropped, no-new-privileges, per-worker CPU/memory/PID/tmpfs ceilings, isolated host namespaces, no device passthrough and secure ephemeral tmpfs scratch space. A configuration validator and runtime Docker-inspect check are part of the smoke gate.

## Required checks after applying

1. Run `make test-release-v026` and require exit code zero.
2. Rebuild/recreate the four workers and run `python scripts/provisioning_worker_sandbox_check.py --runtime`.
3. Run `bash scripts/ci/smoke-compose-stack.sh` and require all API/product checks and all four runtime worker checks to pass.
4. Run the full-platform GitHub Actions workflow; preserve commit SHA, workflow URL, and built image digests.
5. Exercise worker restart, SIGTERM/graceful shutdown, job lease expiry, duplicate job delivery, queue backpressure and resource-limit behavior in a disposable staging environment.

## Not resolved by v0.26.0

- No per-job VM/microVM or equivalent hostile-code isolation boundary.
- No cloud egress allowlist or production network segmentation policy.
- No live AWS disposable-account acceptance (role assumption, customer S3 state backend, actual Terraform plan/apply, verification and manual cleanup).
- No BuildKit end-to-end acceptance, signed artifact provenance, deployed agent acceptance, payment test-mode acceptance, independent penetration test, or restore drill.

The compose hardening is a minimum defense-in-depth step. It is not a substitute for per-job execution isolation and does not make the control plane production-certified.

## Next milestone

After v0.26.0 is green, the next release should validate a real AWS staging vertical slice using a disposable account: external ID role trust, account identity, customer-owned versioned/private/encrypted S3 state backend, lock-file contention, one approved create-only template, exact-plan approval, post-apply verification, revocation and documented manual cleanup. Do not connect production customer accounts until that test and an independent IAM/security review pass.
