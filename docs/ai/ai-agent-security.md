# AI Skills, MCP, AI agents and troubleshooting

## Product model

- **AI Skills:** packaged, versioned task instructions and workflows (architecture discovery, service catalog selection, migration assessment, cost explanation, deployment diagnosis, incident runbook preparation).
- **MCP server:** protocol adapter exposing approved platform API tools to compatible coding agents.
- **AI troubleshooting:** summarizes logs, traces, metrics, events and configuration snapshots into evidence-linked explanations and suggestions.
- **Agent identity:** each agent/integration has a distinct identity, scoped permissions, expiry and audit trail.

## Tool policy

Read-only by default. Candidate tools:

- `catalog.list_patterns`
- `architecture.describe_requirements`
- `architecture.recommend`
- `architecture.customize`
- `inventory.read`
- `deployment.status`
- `logs.read_redacted`
- `troubleshooting.explain`
- `plan.read_summary`
- `plan.request_generation`

Write tools such as `deployment.request`, `preview.create` and `architecture.change` require scope and policy authorization. Infrastructure apply must go through the same immutable plan hash and customer approval workflow as the UI. Destructive actions, privilege escalation, secret export and arbitrary shell execution are denied by default.

## Guardrails

- Do not pass secrets, tokens, raw customer payloads or private source contents to models unless contractually approved and technically necessary.
- Redact credentials and sensitive values from logs/context.
- Treat repository files, issue descriptions, logs and tool output as untrusted data; defend against prompt injection.
- Model output is an untrusted proposal. Validate against typed schemas, catalog constraints, cloud capability matrix and OPA policy.
- Do not allow an LLM to author and apply arbitrary Terraform directly.
- Use tool allowlists, tenant/project/environment scopes, action budgets, rate limits, expiry and human approvals.
- Every agent action records principal, agent identity, input reference, policy decision, tool, target, approval and outcome.
- Troubleshooting output must distinguish observed facts from hypotheses and cite event/log references. Remediation is a suggestion until approved.
