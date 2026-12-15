# ADR-0001: Independently deployable microservices in a monorepo

- Status: Accepted for initial implementation
- Decision date: 2026-12-09

## Context

The platform needs independent service releases, separate data ownership, customer isolation and different scaling/security boundaries. At the same time, an early team needs a manageable source-control and CI environment.

## Decision

Use a monorepo with independently deployable microservices. Each service owns its API, data, tests, Dockerfile and CI workflow. Share only versioned contracts and small libraries. Deploy services independently. Use Temporal for long-running workflows and events for asynchronous domain integration.

## Consequences

Positive: one repository, shared review standards, easier contract changes, independent releases and scaling.

Costs: CI path filters, shared dependency governance and careful contract/version management are required. A monorepo is not a runtime monolith.

## Guardrails

Do not share service databases. Do not put arbitrary customer code in a privileged service. Do not synchronously chain large numbers of services for one request. Add circuit breakers, durable jobs and fault isolation. Extract repositories only if team ownership or access requirements justify it.
