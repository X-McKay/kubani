"""Shared operational inventory. Chart names are for offline manifest drift checks."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Workload:
    tier: str
    namespace: str
    kind: str
    name: str
    service: str | None = None
    chart: str | None = None

    @property
    def key(self):
        return f"{self.namespace}/{self.name}"


WORKLOADS = (
    Workload("Core", "kube-system", "Deployment", "coredns", "kube-dns"),
    Workload("Core", "kube-system", "Deployment", "metrics-server", "metrics-server"),
    Workload("Core", "kube-system", "Deployment", "local-path-provisioner"),
    Workload("Core", "kube-system", "Deployment", "traefik", "traefik"),
    Workload("Core", "flux-system", "Deployment", "source-controller", "source-controller"),
    Workload(
        "Core", "flux-system", "Deployment", "notification-controller", "notification-controller"
    ),
    Workload("Core", "flux-system", "Deployment", "helm-controller"),
    Workload("Core", "flux-system", "Deployment", "kustomize-controller"),
    Workload("Core", "cert-manager", "Deployment", "cert-manager", "cert-manager"),
    Workload("Core", "external-dns", "Deployment", "external-dns", "external-dns"),
    Workload("Core", "gpu-operator", "Deployment", "gpu-operator", "gpu-operator"),
    Workload("Core", "database", "StatefulSet", "postgresql", "postgresql"),
    Workload("Core", "cache", "StatefulSet", "redis-master", "redis-master", "redis"),
    Workload("Core", "auth", "Deployment", "authentik-server", "authentik-server", "authentik"),
    Workload("Core", "auth", "Deployment", "authentik-worker", chart="authentik"),
    Workload(
        "Platform", "temporal", "Deployment", "temporal-frontend", "temporal-frontend", "temporal"
    ),
    Workload("Platform", "vllm", "Deployment", "vllm", "llm-engine"),
    Workload("Platform", "vllm", "Deployment", "vllm-fast", "fast-model-engine"),
    Workload("Platform", "vllm", "Deployment", "gpu-broker-main", "llm-api"),
    Workload("Platform", "vllm", "Deployment", "gpu-broker", "fast-model-api"),
    Workload("Platform", "database", "Deployment", "qdrant", "qdrant"),
    Workload("Platform", "database", "Deployment", "falkordb", "falkordb"),
    Workload("Platform", "registry", "Deployment", "registry", "registry"),
    Workload(
        "Platform",
        "monitoring",
        "Deployment",
        "prometheus-server",
        "prometheus-server",
        "prometheus",
    ),
    Workload("Platform", "monitoring", "StatefulSet", "alertmanager", "alertmanager", "prometheus"),
    Workload("Platform", "monitoring", "Deployment", "alertmanager-ntfy", "alertmanager-ntfy"),
    Workload("Platform", "monitoring", "Deployment", "grafana", "grafana"),
    Workload("Platform", "monitoring", "StatefulSet", "loki", "loki"),
    Workload("Platform", "monitoring", "DaemonSet", "alloy", "alloy"),
    Workload("Platform", "monitoring", "Deployment", "ntfy", "ntfy"),
    Workload("Optional", "cache", "StatefulSet", "redis-replicas", "redis-replicas", "redis"),
    Workload("Optional", "vllm", "Deployment", "vllm-embeddings", "embeddings-api"),
)
# The chart creates this Service without deploying an internal frontend.
EMPTY_SERVICES = {"temporal/temporal-internal-frontend"}
ROOTS = {
    "flux-system",
    "infrastructure",
    "databases",
    "apps",
    "keycloak",
    "agent-platform-policies",
    "agent-platform-workloads",
    "tetragon-policies",
}
TCP = {
    "postgres.almckay.io": 5432,
    "redis.almckay.io": 6379,
    "falkordb.almckay.io": 6380,
    "temporal.almckay.io": 7233,
}
HTTPS = {
    f"{name}.almckay.io"
    for name in ("auth", "temporal", "falkordb", "qdrant", "grafana", "prometheus")
}
DNS = HTTPS | TCP.keys() | {"llm.almckay.io"}
