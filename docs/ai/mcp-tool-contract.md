# MCP tool contract (planned)

MCP is a protocol surface over the same public platform API and authorization model; it is not a privileged side door.

Initial read-only tools:

- `catalog.list_patterns`
- `architecture.get_requirements`
- `architecture.recommend`
- `architecture.get_version`
- `inventory.list_resources`
- `deployment.get_status`
- `deployment.get_logs_redacted`
- `plan.get_summary`
- `troubleshooting.explain`

Controlled write tools:

- `architecture.update_draft`
- `preview.request_create`
- `deployment.request_release`
- `provisioning.request_plan`

Every tool call must validate organization/project/environment/resource scope, agent identity, token expiry, quota and policy. The tool may request a plan but cannot bypass a customer's plan approval or provider authorization. Destruction, secret access and broad IAM changes remain denied by default.
