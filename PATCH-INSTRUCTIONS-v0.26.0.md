# Apply BYOC v0.26.0 — worker sandbox hardening

**Baseline:** v0.25.0. Apply this additive overlay to the existing project. Preserve `.env`, Keycloak, PostgreSQL/Redis volumes, customer records, Terraform state and cloud credentials.

## Changed files

- `docker-compose.yml` — hardening for four background workers.
- `.env.example` — worker memory/CPU tuning variables.
- `scripts/provisioning_worker_sandbox_check.py` — Compose and runtime validator.
- `scripts/ci/smoke-compose-stack.sh` — runtime validator invocation.
- `scripts/tests/test_provisioning_worker_sandbox.py` — validator regression tests.
- `scripts/tests/test_compose_stack_smoke.py` — smoke integration tests.
- `Makefile` — v0.26 validator and release targets.
- `CHANGELOG*`, `BUILD_STATUS*`, `PRODUCTION_READINESS*`, `PATCH-INSTRUCTIONS*`, `PATCH-MANIFEST*`, and `docs/provisioning/worker-sandbox-hardening-v0.26.0.md`.

No third-party dependency or database migration is required.

## Apply

From the existing repository root:

```bash
cd /mnt/d/Startup.v2/startupV2
git status --short
unzip -o ~/Downloads/byoc-v0.26.0-worker-sandbox-hardening.zip -d .
git diff --check
```

Merge the new worker memory/CPU variables from `.env.example` into your existing `.env` only if you want to override the defaults. Do not replace `.env`.

## Validate configuration and tests

```bash
source .venv/bin/activate
python -m pytest -q scripts/tests/test_provisioning_worker_sandbox.py scripts/tests/test_compose_stack_smoke.py
python -m compileall -q scripts
ruff check services packages scripts

docker compose config --quiet
make validate-worker-sandbox-v026
```

## Rebuild and recreate only the affected workers

```bash
docker compose up -d --build \
  infrastructure-worker pipeline-worker provisioning-worker deployment-preview-sweeper

python scripts/provisioning_worker_sandbox_check.py --runtime
bash scripts/ci/smoke-compose-stack.sh
docker compose ps
```

The script checks the effective Docker settings for all four workers. It fails closed if a worker is missing, runs as root, has a writable root filesystem, retains capabilities, exceeds its per-worker resource ceilings, has unbounded scratch tmpfs, has writable credential mounts, shares host network/PID/IPC/UTS namespaces, has device passthrough or mounts the Docker socket.

## Full release gate

```bash
make test-release-v026
```

Then push the changes and require the full-platform GitHub Actions workflow to pass. Do not use `docker compose down -v`, prune volumes, reset a database or apply customer infrastructure during this patch.

## Security caveat

This patch hardens the existing Compose worker boundary. It does not create one VM/microVM per job, set cloud egress allowlists or independently audit Docker/host isolation. Those remain required before hostile/untrusted customer workloads are accepted in hosted production.
