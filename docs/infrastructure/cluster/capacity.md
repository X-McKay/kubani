# Capacity Ledger

Run `just capacity` for the rollout gate, `just capacity --json` for the
same measurements in bytes, or `just capacity --offline` to validate and
print the policy without network access. **A PR that adds or resizes a workload edits
this file as part of the same PR** — see roadmap section 9.1 rule 5 and
the [platform release process](../operations/release-process.md)'s
mandatory capacity ledger check.

## Nodes

Allocatable and the ceiling policy for each. "Mem ceiling %" is the
working-set percentage a node is not expected to cross; going over it
stops a rollout in progress (see the release process's "stop the line"
rule).

| Node | Role | CPU alloc | Mem alloc (GiB) | Mem ceiling % | Notes |
|---|---|---|---|---|---|
| asio | control plane, etcd | 8 | 15 | 65 | no new app workloads |
| rig0 | platform node | 27.5 | 25 | 75 | target for all new services; 25.4 GiB allocatable of 59 GiB (measured 2026-11-12, the rest is reserved for the workstation), and `kubectl top nodes` counts the workstation's own processes against it |
| sparky | GPU, tainted nvidia.com/gpu | 15.5 | 110 | 80 | only vLLM, Alloy, DCGM; verify unified memory separately |
| strix | small worker, database role | 7 | 13 | 80 | overflow only; Postgres and FalkorDB use spare memory as cache, so stays at the 80% stop-the-line threshold rather than above it |

## Reading the report

The gate compares NodeMetrics working-set bytes with live Node allocatable
memory. Headroom is the ceiling in bytes minus the working set, shown in
GiB. A reading strictly above the ceiling stops a rollout immediately,
even when the rounded display looks equal. The existing Prometheus alert
uses a separate host formula and waits 15 minutes. It can disagree.
Neither Prometheus nor Grafana is needed here.

- Exit 0 means every measured node is within budget. Exit 1 means a breach,
  including a measured breach of sparky's independent unified-memory floor.
  Exit 2 means the gate is incomplete, even if another node is over budget.
  Check for a malformed policy, missing or unexpected nodes, unusable
  allocatable memory or NodeMetrics outside the last 120 seconds.
- Linux MemAvailable comes directly from node exporters on the tailnet.
  Kubernetes MemoryPressure is a separate node condition. Either may be
  unknown without changing the working-set result. Verify sparky's floor
  on the host before releasing if exporter data is unavailable.
- For a breach, compare the largest fresh PodMetrics samples on that node.
  Unattributed is the signed difference from **all** measured active pods.
  Host activity, sampling skew and missing pod data can contribute.
  The namespace table sums declared regular container requests, excluding
  Failed and Succeeded pods. Requests do not measure consumption.

## Workloads

Every workload with a requests/limits line, and the node it targets.
Figures for anything not yet live are starting values, to be corrected
from the observed-use snapshot after one week per roadmap section 9.2 —
the vLLM figures below already reflect that correction from the 2026-09-29
baseline.

| Service | Namespace | CPU req/lim | Mem req/lim | Node |
|---|---|---|---|---|
| gpu-broker | vllm | 100m / 1 | 128Mi / 512Mi | rig0 |
| gpu-broker-main | vllm | 100m / 1 | 128Mi / 512Mi | rig0 |
| vLLM main | vllm | 2 / — | 64Gi / 72Gi | sparky |
| vLLM fast | vllm | 500m / — | 12Gi / 16Gi | sparky |
| vLLM embeddings (on since MCP M3) | vllm | 500m / — | 12Gi / 14Gi | sparky |
| Prometheus server | monitoring | 250m / 2 | 3Gi / 6Gi | strix |
| Alertmanager (ephemeral storage) | monitoring | 50m / 200m | 64Mi / 256Mi | rig0 |
| kube-state-metrics | monitoring | 50m / 200m | 128Mi / 256Mi | rig0 |
| Grafana | monitoring | 100m / 500m | 256Mi / 512Mi | rig0 |
| Loki (single binary) | monitoring | 200m / 1 | 512Mi / 1Gi | rig0 |
| Alloy (DaemonSet) | monitoring | 100m / 500m | 128Mi / 384Mi | every node |
| ntfy | monitoring | 20m / 100m | 32Mi / 128Mi | rig0 |
| Probe sidecar (vLLM watchdog) | vllm | 20m / 100m | 32Mi / 64Mi | sparky |
| agentgateway control plane | ai-gateway | 100m / 500m | 128Mi / 512Mi | rig0 |
| agentgateway data plane | ai-gateway | 100m / 1 | 128Mi / 512Mi | rig0 |
| Tempo (monolithic) | monitoring | 200m / 1 | 512Mi / 1Gi | rig0 |
| Tetragon agent + export sidecar (eBPF trial) | tetragon | 120m / 1.1 | 288Mi / 832Mi | strix |
| Tetragon operator | tetragon | 20m / 200m | 64Mi / 128Mi | rig0 |
| kubernetes-mcp (MCP M2) | mcp | 50m / 500m | 64Mi / 256Mi | rig0 |
| graphiti-mcp (MCP M3) | mcp | 100m / 1 | 384Mi / 1Gi | rig0 |
| postgres-mcp (MCP M4) | mcp | 50m / 500m | 128Mi / 512Mi | rig0 |
| github-mcp (MCP M5) | mcp | 50m / 500m | 64Mi / 256Mi | rig0 |
| agent-sandbox controller (OpenShell O1) | agent-sandbox-system | 20m / 500m | 64Mi / 256Mi | rig0 |
| OpenShell gateway (O2) | openshell | 100m / 1 | 256Mi / 1Gi | rig0 |
| OpenShell sandboxes, all together (O2 quota ceiling) | openshell-sandboxes | 4 / 4 | 8Gi / 8Gi | rig0 (O3 confirms placement) |
| Keycloak (Agent Runtime Platform KC1) | auth | 250m / 2 | 768Mi / 1536Mi | strix |
| aps-redis (Agent Runtime Platform AP2) | agent-platform | 50m / 500m | 128Mi / 512Mi | strix |
| ratelimit, 2 replicas (Agent Runtime Platform AP2) | agent-platform | 50m / 500m each | 64Mi / 256Mi each | strix, rig0 |
| Agent Policy Service, 2 replicas (Agent Runtime Platform AP3) | agent-platform | 100m / 1 each | 128Mi / 512Mi each | strix, rig0 |
| Registry Controller (Agent Runtime Platform AP4) | agent-platform | 50m / 500m | 128Mi / 384Mi | strix |
| Agent Registry | agent-platform | 50m / — | 128Mi / 512Mi | strix |
| Registry provisioner (one per cluster) | agent-platform | 25m / — | 96Mi / 256Mi | strix |
| Registry evaluator (one per cluster) | agent-platform | 25m / — | 96Mi / 256Mi | database role |
| Session interface tenant-test | agent-platform | 50m / 500m | 128Mi / 512Mi | with the Session Runner |
| Agent Registry database init (one-shot Job, runs once per password generation) | database | 10m / 200m | 32Mi / 128Mi | rig0 (platform role) |
| temporal-mtls Envoy (Agent Runtime Platform AP5) | temporal | 20m / 500m | 32Mi / 128Mi | strix |
| Session Runner tenant-test (Agent Runtime Platform AP5) | agent-platform | 100m / 1 | 256Mi / 1Gi | strix |
| Cleanup reconciler tenant-test (Agent Runtime Platform AP5) | agent-platform | 100m / 1 | 256Mi / 1Gi | strix |
| Bounded budget conformance backend | agent-platform | 25m / 250m | 32Mi / 128Mi | rig0 (AMD64 platform) |
| Conformance harness (Agent Runtime Platform, spec 15; one-shot Job, applied by hand per run) | agent-platform | 100m / 1 | 256Mi / 1Gi | strix |
| T23 checkpoint worker (temporary one-shot Job, inactive template; one exclusive run) | agent-platform | 100m / 1 | 256Mi / 1Gi | strix |
| T24 lifecycle worker (temporary Deployment, zero-replica template; one exclusive run) | agent-platform | 100m / 1 | 256Mi / 1Gi | strix |
| netpol-attestor (Agent Runtime Platform AP6, DaemonSet) | agent-platform | 20m / 200m | 64Mi / 192Mi | every agent-sandbox node (rig0) |
| ARC runner kubani-zetra-agents (agent releases; one ephemeral Kata pod per job, 0 idle, at most 2: runner 250m / 4Gi plus dind 500m / 4Gi requests, plus Kata overhead 600m / 160Mi; dind memory limit covers its 3Gi tmpfs) | arc-runners | 1350m / — each | 8352Mi / 8Gi each (runner 4Gi, dind 4Gi; the request adds the overhead) | rig0 (platform role, Kata) |
| ARC runner kubani-zetra (platform image builds; the same pod with the 8Gi divided as runner 1Gi, dind 7Gi with 5Gi tmpfs; at most 1) | arc-runners | 1350m / — | 8352Mi / 8Gi | rig0 (platform role, Kata) |
| ARC listeners, one per scale set (2; no requests or limits set) | arc-systems | — / — | — / — | rig0 (platform role) |

An ARC runner pod requests the memory it may use, so the scheduler places two
on rig0 and holds a third; see "Memory on rig0" in
`infrastructure/gitops/apps/arc-runners/README.md` for the measurements.

vLLM main and fast carry a memory request now (Phase 0.4); embeddings
was at `replicas: 0` (optional tier) and runs since MCP M3 (2026-10-18,
for Graphiti), at the ledger figure that was agreed in advance. Everything
else below the vLLM rows is planned (Phase 0.1 onward) and lands as its
own PR, each editing this file when it does. Tempo is live as of roadmap
2.6 (this PR); its request/limit figures above are unchanged from the
original estimate.

## Observed use (2026-09-30 snapshot, `kubectl top nodes`)

| Node | Working-set memory |
|---|---|
| asio | 42% |
| rig0 | 53% |
| sparky | 26% cgroup-visible, plus ~48 GiB GPU-resident |
| strix | 18% |

On sparky, GPU-resident memory can be absent from the working set.
Check the independent available-memory floor below on every release.

## Reading cadence (roadmap 9.3)

Every stage of a rollout is read against this table at T+15 min, T+2 h,
and T+24 h; the 24 h reading is what corrects a ledger line from a
starting estimate to an observed one.

| Signal | Where | Threshold that stops a stage |
|---|---|---|
| Node memory % (working set) | `just capacity` | any node above its ceiling above |
| Node memory on sparky incl. GPU | `free -g` on the node, `DCGM_FI_DEV_FB_USED`, vLLM "Free memory on device" log line | available below 15 GiB |
| Pod restarts | kube-state-metrics `kube_pod_container_status_restarts_total` | any restart of a new service in the soak window |
| OOMKilled | `kube_pod_container_status_last_terminated_reason` | any |
| CPU throttling | `container_cpu_cfs_throttled_periods_total` | above 25% of periods for a hot-path pod (gateway, broker) |
| PVC fill | `kubelet_volume_stats_used_bytes` | above 70% |
| Prometheus own TSDB | `prometheus_tsdb_head_series` | growth above 20% after a stage that added no targets |
| GPU | `DCGM_FI_DEV_GPU_UTIL`, power, `DCGM_FI_DEV_XID_ERRORS` | any Xid |
| Flux | `gotk_reconcile_condition` | not Ready for more than one interval |

## Related documentation

- [Platform release process](../operations/release-process.md) — the
  capacity ledger check as a mandatory change-record field
- [Node maintenance](../operations/node-maintenance.md) — what runs on
  each node and what a drain does to it
- `docs/plans/active/2026-09-29-inference-platform-roadmap.md` sections
  9.2–9.3 — the source rollout-time figures this ledger was seeded from
