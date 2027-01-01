# Apply BYOC v0.41.0 — cumulative v0.40 fix + FinOps CSV export

This ZIP is a cumulative source overlay for the v0.39 checkout. It includes the v0.40.0 calendar-boundary/signal-lifecycle correction and v0.41.0 audited CSV export. Apply it **before** rerunning the old v0.39 release target. It does not contain customer data, `.env` files, credentials, virtual environments, node_modules, Docker volumes, Terraform state, or cloud resources.

## 1. Back up your repository

```bash
cd /mnt/d/startup.v2/startupv2
git status --short
git add -A
git commit -m "checkpoint before BYOC v0.41.0"
```

## 2. Extract at the repository root

```bash
unzip -o byoc-v0.41.0-finops-csv-export.zip -d .
```

The archive paths are repository-relative. It overwrites only the included source/docs files. Review `PATCH-FILES-v0.41.0.txt` first if you have local edits to these files.

## 3. Re-run the previously failing checks

```bash
source .venv/bin/activate
make test-console-ui-v039
make test-release-v039
```

Those commands are deliberately retained for checking the existing v0.39 gate after the corrected `test_finops.py` is installed. Do not expect them to pass before applying this ZIP.

## 4. Run v0.40/v0.41 acceptance targets

```bash
make test-finops-signal-lifecycle-v040
make test-finops-spend-export-v041
make test-release-v041
```

`test-release-v041` inherits the full v0.40 -> v0.39 release chain, then runs the new export tests and changed-file lint/compilation checks. Use your normal installed Docker/Terraform/dashboard tooling for the inherited gates.

## Feature

The FinOps console now offers **Export current period CSV**. The API route is `GET /v1/finops/spend/export.csv`; it checks organization membership and the `finops_actual_spend` entitlement, limits date/row scope, defends textual CSV fields against spreadsheet formulas, does not cache financial exports, and writes a `spend.exported` audit record. No database migration is required.
