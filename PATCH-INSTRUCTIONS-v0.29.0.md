# Apply BYOC v0.29.0

1. Back up the repository and confirm the working tree is clean.
2. Apply the ZIP overlay at the repository root, or apply the Git patch with `git apply --check` first. Do not overwrite `.env`, cloud credentials, `secrets/`, PostgreSQL volumes, Terraform state or customer data.
3. Review `.env.example`. The provisioning worker receives bounded defaults for Terraform child CPU time, file size, open files, process count and diagnostic output. Use the defaults initially; tune only after staging load tests.
4. Rebuild the provisioning API/worker images so the new `terraform_exec_sandbox.py` is copied into the image. Recreate the provisioning worker; do not rely on a running container seeing changed Python files.
5. Run `ruff check services packages scripts`, `python -m compileall -q services packages scripts`, the provisioning-service test suite and `make test-provisioning-sandbox-v029`.
6. Run the worker sandbox validator and local Compose smoke. Confirm that provisioning-worker runs as UID/GID `65532`, with a read-only root filesystem, all capabilities dropped, `no-new-privileges`, finite cgroup limits and no host/Docker-socket access.
7. Configure `BYOC_PROVISIONING_TEST_DATABASE_URL` to a **disposable** PostgreSQL 16 database with migrations applied, then run `make test-release-v029`. This target deliberately fails if the PostgreSQL URL is missing.
8. Push to a feature branch and require every GitHub Actions full-platform test, lint, Terraform, dashboard, container and PostgreSQL job to pass. Do not bypass skipped/failing jobs.
9. In staging, exercise a harmless plan and a read-only drift scan; verify timeout/output-limit failure handling and that the Terraform workspace disappears after success and failure. Do not test a kill/retry by interrupting a real apply; use a disposable customer sandbox and reconcile any uncertain apply.
10. Promote only after the separate per-job VM/microVM runtime and egress controls have been assessed for the workloads you intend to support. v0.29 is not that isolation runtime.

## Recommended WSL commands

```bash
cd /mnt/d/startup.v2/startupv2
source .venv/bin/activate

git status --short
# Apply the ZIP overlay from the download directory, or apply the .patch with:
# git apply --check ~/Downloads/byoc-v0.29.0-terraform-process-controls.patch
# git apply ~/Downloads/byoc-v0.29.0-terraform-process-controls.patch

ruff check services packages scripts
python -m compileall -q services packages scripts
cd services/provisioning-service
PYTHONPATH="$PWD:../../packages/platform-common" python -m pytest -q
cd ../..
python -m pytest -q scripts/tests/test_provisioning_worker_sandbox.py scripts/tests/test_compose_stack_smoke.py
python scripts/provisioning_worker_sandbox_check.py
bash scripts/ci/smoke-compose-stack.sh
make test-provisioning-sandbox-v029

# Set this only to a disposable, migrated PostgreSQL 16 database.
export BYOC_PROVISIONING_TEST_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:5432/DISPOSABLE_DB'
make test-release-v029
```

The URL above is a placeholder. Never point the release test at a production/customer database.
