# Terraform provider vs. standard Terraform/Helm ecosystem vs. source export

These are three different integration surfaces. Do not confuse them.

## A. Standard Terraform/OpenTofu providers

AWS, Azure and Google providers communicate with the respective cloud APIs and manage cloud-native resources. Customers can use these providers today without our company publishing a provider. Our platform can generate or reference these provider resources inside customer-owned Terraform/OpenTofu source.

## B. Helm and Kubernetes ecosystem

The Kubernetes and Helm providers manage Kubernetes objects and Helm releases. A Helm chart packages Kubernetes resources for an application. These tools do not replace cloud infrastructure provisioning for the cluster, VPC/VNet, load balancers, disks or managed databases.

## C. Our own Terraform provider

A custom `byoc` provider would be a Go plugin that communicates with Terraform through the Terraform Plugin Protocol and calls our public platform API. It lets customers manage **our platform objects** declaratively from HCL. It is not a replacement for the AWS/Azure/Google providers.

Candidate resources/data sources after API stabilization:

- `byoc_project` resource.
- `byoc_environment` resource.
- `byoc_architecture` data source/resource.
- `byoc_deployment` resource (creation must honor the platform's approval flow).
- `byoc_preview_environment` resource.
- `byoc_policy_binding` resource.
- `byoc_catalog` data source.
- `byoc_entitlement` data source (careful not to expose secrets/billing details).

A Terraform provider is useful for platform engineers, GitOps workflows, reproducible customer setup and agent-driven automation. It adds maintenance cost: provider schema/version compatibility, import behavior, state upgrade/migration, acceptance tests, docs and release management. Implement it after public API contracts and core lifecycle semantics are stable. Use HashiCorp's Terraform Plugin Framework and its provider testing tools for a new provider.

## D. Source-code export

Source export is a downloadable versioned bundle customers use independently of our platform. Depending on their selected runtime/provider it may contain:

- Terraform/OpenTofu root configuration and tested modules.
- Provider and module version constraints.
- Variables, outputs and non-secret example values.
- Dockerfile and Docker Compose files.
- Kubernetes manifests and/or Helm chart.
- CI/CD starter workflow for GitHub Actions or another supported system.
- Architecture manifest, diagrams, README, requirements and validation results.
- SBOM/provenance metadata where available.

It must not include live credentials, secrets, a Terraform state file, a saved binary plan, customer production data or provider tokens. Generated bundles need immutable version IDs/checksums, compatibility metadata and a way to reproduce the same output.

## Practical example

A customer can use both:

- `aws` provider to create a VPC, security groups, ECS/EKS, RDS and buckets in their AWS account.
- `byoc` provider to declare a project/environment/deployment in our platform.
- `helm` provider to install an application chart into a Kubernetes cluster.

Alternatively, the customer can download the generated cloud/runtime source and run their own pipeline without using the `byoc` provider. The provider is an optional integration, not a prerequisite for source export or managed execution.
