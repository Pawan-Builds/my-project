# BYOC v0.23.4 build status

## Scope

Targeted correction for the two failures in the supplied December 17, 2026 GitHub Actions logs. This is an incremental patch on top of the v0.23.3 source state.

## Changes

1. The architecture-advisor test job already installs `requirements-dev.txt`; that manifest now declares `boto3>=1.35,<2`, which provides both `boto3` and its `botocore` dependency used by `scripts/export-aws-cost-explorer.py` and `tests/test_aws_cost_export.py`. The dependency remains a development/test dependency and is not copied into the production Architecture Advisor image.
2. The architecture-advisor workflow now watches `scripts/export-aws-cost-explorer.py`, ensuring modifications to this test target trigger the corresponding job.
3. The Entitlements Docker build now uses `context: .` and `file: services/entitlements-service/Dockerfile`. The Dockerfile's `COPY services/...` and `COPY packages/...` instructions are all relative to the repository root.

## Checks performed while preparing this patch

- Reviewed the two supplied CI logs and matched their failing commands and Docker build input paths against the reconstructed v0.23.3 source baseline.
- Confirmed the Architecture Advisor workflow already installs `requirements-dev.txt`; the new dependency therefore enters the same CI environment that runs the exporter tests.
- Confirmed each Entitlements Dockerfile `COPY` source path exists relative to the repository root in the source baseline.
- Confirmed root `.dockerignore` excludes environment secrets, local virtual environments, databases, logs and build artifacts while retaining the source paths required by this image.
- No test was removed, weakened, conditionally skipped or marked as allowed-to-fail.

## Required validation after applying

From the repository root:

```bash
python -m pip install -r services/architecture-advisor-service/requirements.txt \
  -r services/architecture-advisor-service/requirements-dev.txt \
  packages/platform-common

PYTHONPATH="services/architecture-advisor-service:packages/platform-common" \
  python -m pytest -q \
  packages/platform-common/tests \
  services/architecture-advisor-service/tests

docker build \
  -f services/entitlements-service/Dockerfile \
  -t entitlements-service:ci \
  .
```

Then push the patch and verify the entire GitHub Actions run. The supplied logs cover only the two failures described above; this patch does not certify unrelated workflows, all GHCR publish jobs, the production deployment, or live customer cloud operations. Docker image build/push and full hosted GitHub Actions validation must be performed in the project's environment.
