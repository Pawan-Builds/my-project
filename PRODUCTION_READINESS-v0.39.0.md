# v0.39.0 production-readiness boundaries

## Implemented

- Interactive preview is no longer disabled by the browser's `inert` attribute or broad pointer-event CSS.
- Protected actions remain subject to the existing backend authentication, organization membership, role and entitlement controls.
- Diagnostics issues GET requests only to the configured `/ready` endpoints. The local control test does not send or save any data.

## Required before promotion

1. Run `npm ci`, `npm run lint` and `npm run build` in `web/dashboard` using the committed lockfile.
2. Start the full Compose stack and open `/console/diagnostics` from the configured dashboard origin.
3. Run the local control test. Confirm that typing, selecting AWS/Azure/GCP, changing region, editing notes, ticking the checkbox and submitting all work.
4. Run the nine service readiness checks. Investigate any unavailable service and confirm its readiness endpoint independently from the host/container network.
5. Sign in, create/select a workspace and test project create, workspace edit, architecture form validation, GitHub integration, FinOps, pipelines, deployments, provisioning, governance, compliance and audit workflows.
6. Verify a Free workspace gets an explicit API 402/403 response for protected actions, and verify the same action only succeeds after a genuine billing event activates the required entitlement and the user's role permits it.
7. Run `make test-release-v039` in the complete development/build environment.

## Do not infer

- A successful UI-control test does not mean provider credentials or payment integrations are configured.
- A successful `/ready` response is service readiness, not an end-to-end transaction check.
- The page being interactive does not unlock paid features.
- No frontend change may replace the backend authorization and entitlement checks.
