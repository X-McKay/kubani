# Interpreting cluster validation

| Mode | Run | Evidence |
|---|---|---|
| Quick | `just validate-cluster --quick` | Workload counts, pods, Service backends, Flux roots and HelmReleases |
| Standard | `just validate-cluster` | Also DNS against Traefik, public HTTPS routes, TCP ports and internal Prometheus readiness through Grafana |
| Full | `just validate-cluster --full` | Also certificates and node Ready conditions |

Add `--json` to any mode. The original `infrastructure/scripts/validate_cluster.sh`
entry point also accepts these flags. Read `checks` for individual outcomes.
Exit 0 permits warnings and declared skips, 1 means a confirmed failure
and 2 means required evidence is unavailable. Inspect all failures even
on exit 2.

- Compare Ready capacity with desired replicas or DaemonSet scheduling.
  A partial rollout warns and still needs verification. Zero Ready fails.
  Only explicitly inactive optional owners may be scaled to zero.
- A Service requires a ready, non-terminating EndpointSlice backend. A public
  sign-in redirect confirms routing only. An unavailable Grafana transport
  leaves internal Prometheus readiness unknown.
- A failed pod may be historical when its controller has enough live
  Ready replacements. Ownership follows ReplicaSets by UID. Unowned
  failures and failed Job pods need investigation.
- `just validate-flux --json` includes dependencies and configured health
  checks. Check the applied revision for the correct source. A failed
  HelmRelease can coexist with a Ready root.
- Read `docs/infrastructure/cluster/cluster-stability.md` for tiers and
  `docs/infrastructure/cluster/capacity.md` for policy, freshness and
  the separate host memory diagnostic.

## Warning events

After confirming cluster identity, list recent warnings across namespaces.
Older events remain visible even after the workload recovers.

```bash
KUBECONFIG=/home/al/.kube/config kubectl get events -A --field-selector type!=Normal --sort-by=.lastTimestamp | tail -20
```
