# BYOC v0.45.0 — Customer launch readiness

- Added a workspace Launch readiness page backed by live authenticated GET requests to entitlements, provisioning, GitHub, pipeline, infrastructure, FinOps, compliance and audit APIs.
- Added truthful states for ready, attention, blocked, not configured and unable to verify; API errors and empty collections cannot become green checks.
- Added a timestamped, read-only JSON readiness export and stale-workspace response fencing so a previous organisation's results cannot overwrite the active workspace report.
- Registered Launch readiness in workspace navigation and added route, API-contract, interactivity and read-only behavior checks.
- Added the 2027 product/launch/revenue plan and pilot scope notes. Readiness is an operational checklist, not a compliance certification.
