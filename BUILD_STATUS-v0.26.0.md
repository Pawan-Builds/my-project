# BYOC v0.26.0 build status

## Scope

v0.26.0 adds a hardened runtime baseline and an automated validator for the four background worker containers. It does not enable new cloud-provider permissions or apply infrastructure.

## Changes

- Hardened `infrastructure-worker`, `pipeline-worker`, `provisioning-worker` and `deployment-preview-sweeper` with explicit non-root identity, read-only root filesystem, dropped Linux capabilities, no-new-privileges, PID/memory/CPU ceilings and secure ephemeral `/tmp` tmpfs mounts.
- Kept runtime credential and BuildKit certificate mounts read-only.
- Added `scripts/provisioning_worker_sandbox_check.py` to validate resolved Compose config and, in runtime mode, effective Docker inspect settings.
- Added unit coverage for missing controls, writable secrets, Docker socket mounts, host networking/namespaces, device passthrough, per-worker resource ceilings and bounded tmpfs.
- Added the runtime check to the full-stack smoke and introduced `make validate-worker-sandbox-v026` / `make test-release-v026`.

## Safety boundary

No migrations, customer database changes, payment changes, cloud IAM changes, Terraform operations or customer-resource mutations are part of this patch. `/tmp` intentionally remains executable so pinned Terraform provider plugins and verified scanner binaries can run; the mount is still `nosuid,nodev` and bounded by tmpfs and container memory limits.

These Compose controls are not an externally isolated per-job sandbox. Hosted production still requires reviewed per-job isolation (VM/microVM or equivalent), outbound egress policy, workload identity, independent security testing and recovery controls.

## Validation in the patch-authoring environment

- Focused sandbox + Compose smoke tests: **24 passed**.
- Complete `scripts/tests` suite: **59 passed**.
- Python `compileall` over `services`, `packages` and `scripts`: passed.
- `bash -n scripts/ci/smoke-compose-stack.sh`: passed.
- PyYAML parsed `docker-compose.yml`; all four worker service declarations were checked for the expected user, read-only root, capability drop, no-new-privileges and tmpfs fields.
- The patch-authoring environment has no Docker CLI/daemon, so `docker compose config`, image builds and live `docker inspect` could not be run here.
- Ruff is not installed and network access prevented installing it here; run `ruff check services packages scripts` in the project's `.venv` before release.

No claim is made that this patch is production certification. Record the local and GitHub Actions results before merging.
