# Demo Playground vs. customer PR preview environments

These are separate features.

## 7-day DevOps Playground (public acquisition demo)

- Safe sample application and sample Git repository.
- Show checkout, tests, Docker build, security scan, deploy and logs.
- Temporary hosted sandbox, no customer cloud account needed.
- Hard CPU/memory/build-minute/egress quotas; no privileged Docker socket exposed to an untrusted workload.
- 7-day maximum lifetime, auto-cleanup and orphan sweeper.
- Do not expose personal or production data. No customer-controlled secrets by default.
- Clearly state that this environment is not a production BYOC deployment.

## Customer PR preview environments (subscription/trial feature)

- Customer connects GitHub/GitLab through a least-privilege app installation.
- Pull request webhook triggers a preview workflow.
- Create one isolated preview environment per permitted PR (namespace or stronger isolation boundary depending on risk).
- Build/test/scan customer code in isolated build workers; deploy immutable image digest.
- Configure preview URL, synthetic/test data, limited credentials and resource quotas.
- Provide logs, health status, TTL and a one-click authorized stop action.
- Clean up on PR close/merge and on TTL expiry. Reconcile orphaned cloud resources.
- Preview quotas, maximum concurrent environments and spend caps must be part of the customer's plan entitlements.
- Never clone production databases/secrets to preview by default. Require explicit sanitized-data workflow if needed.
