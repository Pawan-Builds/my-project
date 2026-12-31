# BYOC v0.23.4 patch instructions

## Baseline

This is a minimal Git patch on top of the v0.23.3 state. It changes only the two affected workflows, the Architecture Advisor test dependency manifest and release-status documentation.

## Apply safely

From the repository root, copy the patch file from the ZIP and run:

```bash
git status --short
git apply --check byoc-v0.23.4-ci-fixes.patch
git apply byoc-v0.23.4-ci-fixes.patch
git diff --check
```

If `git apply --check` reports a conflict, do not force the patch or overwrite files. The working tree differs from the v0.23.3 baseline; inspect the relevant workflow files and rebase the three source changes manually.

## Expected source changes

- `services/architecture-advisor-service/requirements-dev.txt`: add `boto3>=1.35,<2`.
- `.github/workflows/architecture-advisor-service.yml`: watch the exporter script in both push and pull-request path filters. The existing `pip install -r requirements-dev.txt` step installs boto3 for these tests.
- `.github/workflows/entitlements-service.yml`: use repository root as Docker context and explicitly select `services/entitlements-service/Dockerfile`.

## Local checks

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

Commit and push after the checks succeed:

```bash
git add .github/workflows/architecture-advisor-service.yml \
  .github/workflows/entitlements-service.yml \
  services/architecture-advisor-service/requirements-dev.txt \
  CHANGELOG.md CHANGELOG-v0.23.4.md \
  BUILD_STATUS.md BUILD_STATUS-v0.23.4.md \
  PATCH-INSTRUCTIONS.md PATCH-INSTRUCTIONS-v0.23.4.md \
  PATCH-FILES-v0.23.4.txt PATCH-MANIFEST-v0.23.4.txt
git diff --cached --check
git commit -m "fix: resolve cost exporter dependency and entitlements image context"
git push origin main
```

Do not mark the release ready until all required GitHub Actions test, container and publishing jobs complete successfully.
