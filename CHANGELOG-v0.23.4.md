# BYOC v0.23.4 — CI dependency and Entitlements image-context fix

- Added the AWS SDK (`boto3`) to the architecture-advisor development/test dependencies. The dependency is not added to the production service image.
- Added the standalone AWS Cost Explorer exporter script to the architecture-advisor workflow path filters so changes to the tested script trigger CI.
- Corrected the Entitlements image build to use the repository root as its Docker context and the service Dockerfile as an explicit file path. This matches the Dockerfile's repository-root `COPY` sources and keeps the root `.dockerignore` protections active.
- No tests are disabled, skipped, deleted or weakened. No application behavior, database schema, payment logic, customer data or cloud resources are changed.

This patch fixes the two failure causes shown in the December 17, 2026 CI logs. A fresh hosted workflow run is still required to verify all remaining jobs and image publishing.
