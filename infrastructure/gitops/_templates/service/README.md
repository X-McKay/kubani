# Service skeleton

`just new-service <name> <namespace>` copies this directory to
`infrastructure/gitops/apps/<name>/`, without this README, and replaces the
placeholders `SERVICE_NAME` and `SERVICE_NAMESPACE` with its arguments. What
to fill in, what to delete and what to change outside the directory is the
skill `.agents/skills/new-service/SKILL.md`.

This directory is a template, not a deployable component. No kustomization
lists it, and every build root skips a directory under
`infrastructure/gitops/` whose name starts with `_`.

## What is in the skeleton, and why

| File | Carries | Why it exists |
|---|---|---|
| `deployment.yaml` | Requests and limits, the restricted `securityContext` at pod and container level, the `topology.kubani.io/role: platform` `nodeSelector`, startup, liveness and readiness probes, `reloader.stakater.com/auto`, an image pinned by digest or sha, Prometheus scrape annotations | These are the fields hand-written manifests kept arriving without |
| `service.yaml` | A ClusterIP in front of the pod | A stable in-cluster name for the Ingress and for other services |
| `netpol.yaml` | Four allow rules that select only this service: Traefik ingress, Prometheus scrape, DNS egress, same-namespace traffic, and a commented placeholder for a cross-namespace path | Every operational namespace denies ingress by default. Each name starts with the service's name so that it cannot replace a namespace's shared policy |
| `namespace.yaml` | The Namespace at the restricted Pod Security level and its `default-deny-ingress` policy. Not listed in `kustomization.yaml` | Listed only when the namespace is new, so the namespace is created in the same Flux Kustomization as what it holds |
| `ingress.yaml` | `ingressClassName: traefik`, the cert-manager annotation, TLS, and a commented forwardAuth middleware line | Traefik is the only TLS terminator; ExternalDNS and cert-manager do the rest once the Ingress exists |
| `pdb.yaml` | `minAvailable: 1` | For a service with two or more replicas that must survive a node drain. On one replica it blocks the drain |
| `auth.md` | Which row of the auth decision table the service uses | The auth model is decided when the service is scaffolded, not after the Ingress is live |

`tests/test_new_service.py` runs the scaffold against this directory.
