# Manifest standards

Read this when adding or changing a workload, a Service, an Ingress or a
NetworkPolicy. The service skeleton in
`infrastructure/gitops/_templates/service/` already carries every item; a
manifest written or edited by hand has to match it.

## Every workload

| Standard | In the manifest | Why |
|---|---|---|
| Selection label | `app.kubernetes.io/name` on the object, the selector and the pod template | Policies, Services and the validation all select on it |
| Requests and limits | `resources.requests` and `resources.limits` on every container | Scheduling and the capacity ledger depend on them |
| Capacity ledger | A line in `docs/infrastructure/cluster/capacity.md`, before the pull request merges | `just capacity` compares the ledger with the cluster |
| Placement | A `topology.kubani.io/` nodeSelector: `role: platform` (rig0) for a new service, `role: database` (strix) for a data store, `usage-class: inference` (sparky) for the GPU. Never a hostname, and not `usage-class: general`, which also matches the control plane node | Nodes change; the labels are the contract |
| GPU node | The `nvidia.com/gpu` toleration as well, copied from `infrastructure/gitops/apps/vllm/deployment.yaml` | sparky is tainted |
| Restricted security context | Per container: `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities: {drop: ["ALL"]}`, `seccompProfile: {type: RuntimeDefault}`, and a numeric `runAsUser`. Per pod: `runAsNonRoot` and the seccomp profile | The restricted Pod Security level. Some namespaces enforce it; every new workload meets it either way |
| Probes | Startup, liveness and readiness | A pod without them is Ready before it serves |
| Reload on change | The annotation `reloader.stakater.com/auto: "true"` on any workload that reads a ConfigMap or Secret | Env vars from `secretKeyRef` or `configMapKeyRef` do not reach a running pod otherwise |
| Configuration | `configMapRef` or `secretRef`. Never a credential inline | `.claude/rules/secrets.md` |
| Replicas | One, unless the workload really scales out | Most services here are singletons with local state |

## Network

Every operational namespace denies ingress by default. A namespace has one
default-deny policy. For the older namespaces it is
`netpol-<namespace>.yaml` in
`infrastructure/gitops/infrastructure/networking/`; for the newer ones it is
in the app's own directory, beside the Namespace. A new namespace follows
the second form: its Namespace and its policies have to be in the same Flux
Kustomization, or the policies fail on a namespace that does not exist yet.
A workload then needs an allow rule for each path it uses:

| Path | Rule |
|---|---|
| Traefik to the service | `allow-traefik-ingress` |
| Prometheus to its metrics port | `allow-monitoring-scrape` |
| The pod to cluster DNS | `allow-dns-egress` |
| Pods in the same namespace | `allow-same-namespace` |
| Any path to or from another namespace | One rule named for the path, and its counterpart on the other side: egress where the traffic leaves, ingress where it arrives |

A service with no allow rule is unreachable, and that looks like a DNS or
Traefik fault. The rules in the table are the names of a namespace's shared
policies. A policy for one service carries the service's name as a prefix,
because a second policy with a shared name replaces the shared one.

## Ingress

- `ingressClassName: traefik`. Traefik is the only TLS terminator.
- The annotation `cert-manager.io/cluster-issuer: letsencrypt-prod`, and a
  `tls` block whose `secretName` is the certificate's Secret. Do not also
  write a Certificate for the same Secret.
- The host is `<name>.almckay.io`. ExternalDNS creates the record.
- How the service is authenticated is decided before the Ingress is live.
  `.claude/rules/auth.md` has the decision table; the result is a row in
  `docs/infrastructure/configuration/authentik-app-access.md`.

## Disruption

A PodDisruptionBudget with `minAvailable: 1` only for a workload that has
more than one replica and must survive a node drain. A singleton with
`Recreate` does not need one, and one would block the drain.

## Namespaces

A new namespace is a manifest too: the Namespace with its Pod Security
labels and its default-deny policy, in the directory of the app that owns
it, and a line in the namespace inventory in `.claude/rules/gitops.md`. The
skeleton's `namespace.yaml` holds both.
