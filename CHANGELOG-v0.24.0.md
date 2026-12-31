# BYOC v0.24.0 — Full-platform CI and release validation

- Added an unfiltered full-platform GitHub Actions gate for every push to `main`, every pull request targeting `main`, and manual dispatch.
- Added a full-platform validation workflow with isolated matrix jobs for all nine backend services, the shared platform package and script tests, plus independent Ruff and Python compilation checks.
- Added a unique, non-overlapping Python test target for the scripts test suite.
- Added a full dashboard validation job using the committed npm lockfile (`npm ci`), TypeScript/route/product checks, and production Next.js build.
- Added Terraform formatting and per-template initialization/validation using Terraform 1.10.5.
- Added Docker Compose validation and builds for all application images, including worker services, then starts the isolated stack and probes all nine APIs, Keycloak realm discovery, and the dashboard. Images are not published from the aggregate validation workflow.
- Added a final release-gate job that fails unless backend, dashboard, Terraform, and container validation all succeed.
- Preserved existing path-filtered service workflows and their existing image-publishing behavior.
- This is a CI/release-validation implementation; it does not certify live cloud provisioning, payment settlement, tenant isolation, recovery, or production operations.
