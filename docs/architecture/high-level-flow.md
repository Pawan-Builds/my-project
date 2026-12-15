# High-level platform flow

```mermaid
flowchart TB
  V[Visitor] --> CAT[Public architecture catalogue]
  CAT --> MODE{Choose workflow}
  MODE --> IDENT[Identify existing - read only]
  MODE --> ADAPT[Adapt existing - assessed adoption]
  MODE --> BUILD[Build new - versioned template]
  BUILD --> ADVISOR[Describe application]
  ADVISOR --> OPTIONS[AI-assisted recommendations + deterministic validation]
  OPTIONS --> EDIT[Customer edits architecture]
  EDIT --> ENT[Active plan/trial entitlement]
  ENT --> ART[Personalized blueprint + reusable source bundle]
  ART --> EXEC{Execution mode}
  EXEC --> MAN[Managed execution]
  EXEC --> EXPORT[Download source]
  EXEC --> GIT[Customer Git pipeline]
  MAN --> PLAN[Generate protected plan]
  PLAN --> APPROVE[Customer approves exact plan]
  APPROVE --> WORKER[Isolated provisioning worker]
  WORKER --> DATA[Customer-owned cloud/data plane]
  EXPORT --> DATA
  GIT --> DATA
  DATA --> OBS[Inventory, preview, monitoring and audit]
```

The public catalogue is generic. The personalized design and implementation artifacts are entitlement-gated. Every managed infrastructure action passes through a protected plan, policy validation and customer approval.
