# Cluster Stability Reference

This document captures the current placement and operational assumptions for the Kubani homelab cluster.

## Node Topology

The cluster runs on a single LAN site with K3s bound to Tailscale. Nodes are labeled by Ansible with:

- `topology.kubani.io/site`
- `topology.kubani.io/network-zone`
- `topology.kubani.io/usage-class`

Workloads should target topology labels rather than hard-coded node names whenever possible. The label schema retains the `site` / `network-zone` axes so adding a future remote node is a relabel rather than a restructure.

## Service Tiers

| Tier | Services | Default state |
|---|---|---|
| Core | coredns, metrics-server, local-path-provisioner, traefik, source-controller, notification-controller, helm-controller, kustomize-controller, cert-manager, external-dns, gpu-operator, postgresql, redis-master, authentik-server, authentik-worker | Always on |
| Platform | temporal-frontend, vllm, vllm-fast, gpu-broker-main, gpu-broker, qdrant, falkordb, registry, prometheus-server, alertmanager, alertmanager-ntfy, grafana, loki, alloy, ntfy | Always on |
| Optional | redis-replicas, vllm-embeddings | Checked whenever replicas are requested |

The monitoring stack moved from Optional to Platform: it is revived, not
paused (roadmap 0.1 and 0.2,
[2026-09-29-inference-platform-roadmap.md](../../plans/active/2026-09-29-inference-platform-roadmap.md)).
Loki is uncommented in `apps/monitoring/kustomization.yaml`; Prometheus,
Alertmanager and Grafana carry explicit replica counts plus Flux
`driftDetection: enabled` so a future hand-scale-to-zero is corrected
automatically instead of silently tolerated. Promtail (end of life 2026-03)
is replaced by Grafana Alloy, which also carries OTel traces in a later
roadmap phase. Alertmanager routes alerts through a small bridge
(`alertmanager-ntfy`) to a self-hosted ntfy instance
(`ntfy.almckay.io`, tailnet-only) for phone push notifications, closing the
gap that let the 2026-09-25 engine stall and backup failure go unnoticed.
The longer-term observability question this revival partially answers is
tracked in
[2026-05-09-audit-followup.md](../../plans/archive/2026-05-09-audit-followup.md).

The [inventory](../../../infrastructure/scripts/cluster_inventory.py) maps each
name above to its namespace, controller and expected Service. Update both in
one change. Tests compare these rows and drift checks use the same controllers.
Only an explicitly scaled-down Optional workload can be inactive. A missing
controller or required Service fails. The Temporal chart also creates an
unused internal frontend Service with no backends.

`just validate-cluster --quick` compares ready and desired capacity and checks
EndpointSlices. A partial rollout warns. Zero ready capacity or no ready,
non-terminating backend fails. Standard mode adds routing and an internal
Prometheus readiness request via Grafana. A sign-in redirect only confirms a
public route. Full mode also checks certificates and nodes. Use
`just validate-flux` for source revisions, dependencies, suspended resources,
HelmReleases, configured health checks and SOPS reference existence.

## Storage Policy

| Workload | Storage Class | Rationale |
|---|---|---|
| PostgreSQL | `longhorn` | durable relational state |
| Redis | `local-path` | cache, fast restart acceptable |
| Qdrant | `longhorn` | expensive vector data |
| FalkorDB | `longhorn` | expensive graph data |
| vLLM model cache | NAS-backed PVC | large model files |
| Alertmanager | `nas-smb` | low-priority shared storage |
| Prometheus | `local-path` or `nas-smb` | rebuildable metrics data |

## Network Isolation

The active network-policy layer covers:

- `monitoring`
- `vllm`
- `database`
- `cache`
- `temporal`

Each operational namespace has a default-deny ingress posture plus explicit allow rules for approved traffic paths.

## Tailscale Recovery

K3s is bound to Tailscale via a systemd drop-in installed by Ansible:

- control plane: `/etc/systemd/system/k3s.service.d/tailscale-recovery.conf`
- workers: `/etc/systemd/system/k3s-agent.service.d/tailscale-recovery.conf`

When Tailscale restarts, K3s restarts as well so Flannel routes are recreated automatically.

## Common Commands

```bash
just validate-cluster
just validate-gitops-build
just validate-flux
just provision
just provision-host strix
```
