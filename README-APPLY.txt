BYOC Platform v0.23.4 — ACTUAL SOURCE FILE PATCH

This archive contains the three changed source/configuration files at their
repository-relative paths. Extract the ZIP directly into the ROOT of your
v0.23.3 repository and allow the three files to overwrite their counterparts.

Before applying, commit or back up your current working tree.

Validation from the repository root:
  git diff --check
  python -m pip install -r services/architecture-advisor-service/requirements.txt -r services/architecture-advisor-service/requirements-dev.txt packages/platform-common
  PYTHONPATH="services/architecture-advisor-service:packages/platform-common" python -m pytest -q packages/platform-common/tests services/architecture-advisor-service/tests
  docker build -f services/entitlements-service/Dockerfile -t entitlements-service:ci .

Changes:
1. Add boto3 to Architecture Advisor development/test dependencies, because
   tests load scripts/export-aws-cost-explorer.py and that script imports boto3.
2. Include that standalone script in the Architecture Advisor workflow path
   filters so changes to the tested script trigger the job.
3. Build the Entitlements image with repository root as context and explicitly
   select services/entitlements-service/Dockerfile. Its COPY instructions
   reference paths under services/ and packages/ from the repository root.

No tests are removed, skipped, weakened or marked as allowed-to-fail.
The local Docker build and hosted GitHub Actions run must still be executed in
your environment. This overlay does not claim that GHCR publishing has passed.
