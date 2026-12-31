# Apply first — BYOC v0.36.0 + v0.37.0

1. Use your tested v0.35 checkout as the baseline.
2. Commit or separately back up your current worktree and database.
3. Extract this ZIP at the repository root so folders such as `services/`, `packages/`, `.github/`, `infra/` and `scripts/` merge into the existing repository.
4. Do not replace `.env`; only copy the new example variables into your protected secret manager or local `.env` after reviewing them.
5. Run the commands in `PATCH-INSTRUCTIONS-v0.36-v0.37.md`.
6. Production promotion remains blocked until the checklist in `PRODUCTION_READINESS-v0.37.0.md` is completed.

The ZIP contains source, tests, workflow and infrastructure configuration at repo-relative paths; it is not a full copy of the repository and does not contain production secrets, state files, databases, credentials or external penetration-test evidence.
