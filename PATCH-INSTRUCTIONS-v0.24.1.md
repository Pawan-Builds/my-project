# BYOC v0.24.1 — Ruff cleanup

This patch fixes the four Ruff errors reported by `make test-release-v024`.
It does not disable lint rules, remove tests, or weaken checks.

From the repository root:

```bash
git status --short
git apply --check byoc-v0.24.1-ruff-fixes.patch
git apply byoc-v0.24.1-ruff-fixes.patch
git diff --check
source .venv/bin/activate
ruff check services packages scripts
make test-release-v024
```

Review `git diff` before committing. If the full target exposes more failures,
fix them rather than skipping checks.
