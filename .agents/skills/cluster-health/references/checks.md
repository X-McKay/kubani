# What the cluster validation checks

Read this when a line of `infrastructure/scripts/validate_cluster.sh` output
needs interpreting, or to pick a mode.

## Modes

| Mode | How to run | Sections |
|---|---|---|
| quick | `./infrastructure/scripts/validate_cluster.sh --quick` | 1 to 4: Kubernetes resources only |
| standard | `just validate-cluster` | 1 to 7: adds DNS, HTTPS and TCP |
| full | `./infrastructure/scripts/validate_cluster.sh --full` | 1 to 9: adds certificates and nodes |

Add `--json` to any mode for machine-readable output. The script sets
`KUBECONFIG` to `~/.kube/config` when it is not set.

## Sections

| # | Section | Checks |
|---|---|---|
| 1 | Core Kubernetes components | CoreDNS, metrics-server, local-path-provisioner, Traefik and its LoadBalancer IP |
| 2 | Flux | The four controllers, every Kustomization, every HelmRelease |
| 3 | Infrastructure services | cert-manager, external-dns, gpu-operator, Prometheus, Grafana, Loki, Alloy, ntfy |
| 4 | Application services | PostgreSQL, Redis, Authentik, Temporal, vLLM, FalkorDB, Qdrant, registry |
| 5 | DNS | Each `*.almckay.io` name resolves to a Traefik address |
| 6 | HTTPS | Each web endpoint answers with a valid certificate |
| 7 | TCP | PostgreSQL 5432, Redis 6379, Temporal 7233, FalkorDB 6380 |
| 8 | Certificates | Every cert-manager Certificate is valid |
| 9 | Nodes | Every node is Ready |

## Reading a line

| Line | Meaning |
|---|---|
| `✓ 1/1 running` | Pods matching the service's selector, running over total |
| `⚠ 1/3 running` | Some matching pods are not running. Dead pod records left by a node restart count in the total, so compare with the Deployment's ready count before treating it as an outage |
| `○ Not deployed (optional)` | An optional-tier service with no pods. That is its declared default and it passes |
| `✗` on a required service | No pods at all for an always-on service. This fails the run |
| DNS `valid Traefik IP` | The name resolves to a node that runs Traefik. A name on the wrong address is a warning when the service still answers |

Tiers are declared in the script beside each service and described in
`docs/infrastructure/cluster/cluster-stability.md`. An HTTPS endpoint backed
by an optional service is probed only while that service has running pods.

## Result

| Summary | Exit | Meaning |
|---|---|---|
| All checks passed | 0 | Nothing to report |
| Operational with warnings | 0 | Non-critical findings; report each |
| Failed | 1 | At least one critical check failed |
| Cluster unreachable | 2 | `kubectl` could not reach the API server; nothing else was checked |
