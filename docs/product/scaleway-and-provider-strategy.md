# Provider strategy: AWS, Azure, GCP and Scaleway

Initial commercial target: AWS, Azure and GCP. Keep the provider adapter interface open for Scaleway as a later fourth public-cloud provider.

Scaleway is a French/European cloud and AI provider. It has compute, storage, networking, GPU and managed Kubernetes services. Kapsule is its managed Kubernetes offering on Scaleway Instances; Kosmos is its managed multi-cloud Kubernetes control plane for connecting nodes across cloud/server environments.

Scaleway should not be confused with a Kubernetes distribution. It is a cloud provider with a managed Kubernetes service.

Before adding it as a supported provider, validate a provider capability matrix: identity federation/delegation, regions/zones, VM, network, block/file/object storage, registry, managed database, managed Kubernetes, load balancing, secrets, pricing source, quotas, billing access, API rate limits and support lifecycle.
