# Scaleway provider evaluation

Scaleway is a European cloud and AI provider in the iliad Group. Its product portfolio includes compute, storage, networking, GPUs and managed Kubernetes. Kubernetes Kapsule is a managed Kubernetes service based on Scaleway instances; Kosmos offers a managed Kubernetes control plane that can connect nodes across different cloud/server environments.

Product decision: keep the provider adapter interface extensible and list Scaleway as a future provider candidate. Do not make it a first-wave launch dependency while AWS, Azure and GCP are still being implemented. Before enabling it, test identity/authentication, region/service coverage, pricing data, network/storage behavior, Terraform provider maturity, Kubernetes lifecycle and support boundaries.

Official references:

- https://www.scaleway.com/en/about-us/
- https://www.scaleway.com/en/docs/kubernetes/
- https://www.scaleway.com/en/developers/api/kubernetes
- https://registry.terraform.io/providers/scaleway/scaleway/latest/docs
