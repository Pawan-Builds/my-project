# Competitive positioning: BYOC platform vs Qovery

Research checked on 2026-12-09. This is a product-planning snapshot, not a permanent competitor fact sheet.

## Qovery capabilities that are already public

Qovery currently describes five platform layers: Kubernetes management/provisioning, application deployment, monitoring/observability, cost/performance optimization, and governance/security. Its public pages list AWS, Azure, GCP and Scaleway; managed and bring-your-own Kubernetes; built-in CI/CD; Terraform provider; service catalog; PR preview environments; rollback; AI Copilot troubleshooting; SAML/OIDC SSO; custom RBAC; and self-hosted control plane on Enterprise. It also offers an API, CLI, MCP server and AI Skill.

Current public pricing page describes a no-cost Free offering tied to a Kubernetes cluster the customer already operates and a 14-day full-featured Starter trial. A local `qovery demo up` experience is also described in Qovery's product material. Verify current terms before using any competitor pricing in sales materials.

## Product implications

Do not market these as unique differentiators: BYOC, AWS/Azure/GCP, Kubernetes, Helm, Terraform, CI/CD, preview environments, MCP, AI troubleshooting, SSO, self-hosting and enterprise RBAC. Qovery already covers many of them.

## Our intended differentiated customer journey

1. Public generic catalogue first.
2. Separate Identify existing / Adapt existing / Build new journeys.
3. Customer describes the application and sees multiple architecture choices with reasons and trade-offs.
4. Customer edits supported components before generating a personalized architecture.
5. Customer selects managed execution, source export or Git-controlled execution.
6. Customer can start with read-only discovery of existing infrastructure and progressively adopt supported resources.
7. A hosted, no-cloud-account-required DevOps Playground demonstrates a small safe CI/CD pipeline; verified paid subscription unlocks premium personalized product capabilities.

These are product hypotheses. They become advantages only if execution quality, experience and customer outcomes are better for a defined customer segment.

## Demo/trial comparison

Qovery's Free plan is described as intended for an existing Kubernetes cluster; its local demo is intended for trying the product on a local k3s cluster; its paid Starter tier has a 14-day trial. Our proposed 7-day hosted Playground would be differentiated by removing the requirement for the visitor to own/operate Kubernetes or connect a cloud account before trying a small CI/CD flow. It must be tightly sandboxed and cost-capped. Historical founding-trial options are not enabled in the v0.21 pay-only release. Any future trial campaign requires a separate pricing, legal and entitlement decision.

## Differentiators to build (not yet implemented)

1. Architecture-first guided recommendations plus editable design.
2. Multi-runtime catalogue (Docker, Compose, managed containers, Kubernetes/Helm and supported patterns).
3. Portable source bundles and customer-controlled Git execution.
4. Progressive adoption of existing VMs, Docker/Compose hosts, Kubernetes and supported cloud resources.
5. A hosted, limited, no-cloud-account Playground plus PR preview environments.

## Avoid unsupported claims

Do not claim Qovery lacks a feature unless a current public or verified product test supports it. Do not compare estimated prices without checking billing period, user/cluster/minute limits, add-ons and support conditions. Do not promise broader runtime compatibility until each target has tests and an explicit support matrix.
