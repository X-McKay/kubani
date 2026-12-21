# The skeleton, file by file

Read this when filling in a scaffolded service. For each file it says what
to set, and when to delete the file. A deleted file also loses its line in
the service's `kustomization.yaml`.

## `deployment.yaml`

| Set | To | Note |
|---|---|---|
| `image` | The pushed image, by digest or CI sha tag | Never `latest` or a tag that moves. The image tags reference of the gitops-change skill has the rules |
| `containerPort` and the `prometheus.io/port` annotation | The port the process listens on | They are two places; the Service's `targetPort` follows the port's name |
| Probe paths | The service's real health endpoints | A wrong path keeps the pod from ever becoming Ready |
| `runAsUser`, `runAsGroup` | The numeric user and group the image runs as | A name does not satisfy `runAsNonRoot` |
| `resources` | Requests and limits from the estimate | The skeleton's are placeholders. The same figures go in the capacity ledger |
| `envFrom` | The ConfigMap or Secret the service reads | Leave the reloader annotation on: without it a changed value does not reach the pod |
| `nodeSelector` | Leave `topology.kubani.io/role: platform` | Change it only for a workload that must run on sparky, and then add the GPU toleration from the comment in the file |
| `replicas` | Leave 1 unless the service really scales out | Two replicas need the PodDisruptionBudget and state that tolerates it |

Remove the two `prometheus.io` annotations when the service exposes no
metrics.

## `service.yaml`

Nothing to set for an HTTP service: port 80 to the container port named
`http`. Delete it only for a workload nothing connects to.

## `ingress.yaml`

| Case | Do |
|---|---|
| Reached by people or clients over `https://<name>.almckay.io` | Keep. Confirm the host. Uncomment the forwardAuth middleware line only when the auth row is "admin UI with no native OIDC" |
| Reached only from inside the cluster | Delete the file, and delete the Traefik policy from `netpol.yaml` |

Do not write a Certificate as well: the annotation on the Ingress creates
it.

## `netpol.yaml`

| Policy | Keep when |
|---|---|
| `<name>-allow-traefik-ingress` | There is an Ingress |
| `<name>-allow-monitoring-scrape` | The pod has the scrape annotations |
| `<name>-allow-dns-egress` | Always |
| `<name>-allow-same-namespace` | The service talks to, or is called by, other pods in its namespace |

These policies select only the service's pods. Two of them carry
`policyTypes: Egress`, so the pod's outbound traffic is denied except to DNS
and its own namespace. Every other destination needs a rule:

| Path | Where the rules go |
|---|---|
| The service to something in another namespace | An egress rule here, named `<name>-allow-to-<target>`, and an ingress rule in the target namespace's policy file. Find that file with `git grep -ln 'namespace: <target>' -- '*netpol*' '*network-policy*'` |
| Something in another namespace to the service | An ingress rule here, and an egress rule on the caller's side if the caller's egress is restricted |
| The service to the internet | An egress rule here to `0.0.0.0/0` with the private ranges excluded, on port 443; copy `allow-github-mcp-internet-egress` from `infrastructure/gitops/apps/mcp/github-mcp.yaml` |

A rule in another namespace's file is a change to that namespace. Say so in
the pull request.

## `namespace.yaml`

| Case | Do |
|---|---|
| The namespace is new | List the file first under `resources:`. It declares the Namespace at the restricted Pod Security level and the namespace's `default-deny-ingress` policy |
| The namespace exists | Delete the file |

## `pdb.yaml`

Keep it only with two or more replicas. On one replica it blocks node
drains.

## `auth.md`

Fill in the row, the reason and the configuration, then copy the inventory
row into `docs/infrastructure/configuration/authentik-app-access.md`. The
file stays in the service's directory as the record of the decision.

## Outside the directory

| File | Change |
|---|---|
| `infrastructure/gitops/apps/kustomization.yaml` | One line for the directory |
| `docs/infrastructure/cluster/capacity.md` | One line: service, namespace, requests and limits, node |
| `docs/infrastructure/configuration/authentik-app-access.md` | The auth inventory row |
| `.claude/rules/gitops.md` | The namespace, when it is new |
| The target namespace's policy file | The counterpart of each cross-namespace rule |
