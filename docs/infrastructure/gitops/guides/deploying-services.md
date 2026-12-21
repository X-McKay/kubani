# GitOps Service Deployment Guide

How a new service reaches the cluster, and why it starts from the skeleton
under `infrastructure/gitops/_templates/service/` instead of hand-written
manifests. The steps themselves are the skill
`.agents/skills/new-service/SKILL.md`; this page explains what they rest on.

## Overview

```
just new-service <name> <namespace>  →  fill in the skeleton  →  preview and checks  →  pull request  →  Flux applies it  →  verify
```

The scaffold writes `infrastructure/gitops/apps/<name>/`. The service joins
the cluster when that directory is listed in
`infrastructure/gitops/apps/kustomization.yaml` and the change is merged to
`main`: the `apps` Flux Kustomization applies it. Flux reads the repository
every minute and reconciles each Kustomization every ten, so a merge is
applied within about ten minutes without anything being done by hand.

There is no `kubani` CLI in this repository. Building and versioning an
image belongs to the workstream that owns the code (see `AGENTS.md`); a
service is deployed here by an image that already exists, pinned by digest.

## Why a skeleton

Each file in the skeleton carries something that hand-written manifests
kept arriving without:

| File | Carries | Why |
|---|---|---|
| `deployment.yaml` | Requests and limits, the restricted `securityContext`, a `topology.kubani.io/role` `nodeSelector`, three probes, the reloader annotation, a pinned image, Prometheus scrape annotations | Scheduling, the capacity ledger, Pod Security and rotation all depend on them |
| `service.yaml` | A ClusterIP in front of the pod | A stable name for the Ingress and for other services |
| `netpol.yaml` | Allow rules for Traefik, Prometheus, DNS and the service's own namespace, each selecting only this service | Every operational namespace denies ingress by default; a service with no allow rule is unreachable |
| `namespace.yaml` | The Namespace and its default-deny policy | Used only for a new namespace, and kept beside the service so that Flux creates the namespace before what is in it |
| `ingress.yaml` | `ingressClassName: traefik`, the cert-manager annotation, TLS | Traefik is the only TLS terminator; ExternalDNS and cert-manager do the rest |
| `pdb.yaml` | `minAvailable: 1` | Only for a service with more than one replica |
| `auth.md` | The row of the auth decision table the service uses | The auth model is a decision made before the Ingress is live |

## What the hostname means

The hostname is always `<name>.almckay.io`, never `.local`. ExternalDNS
publishes the name in Cloudflare with the Tailscale addresses of the nodes
that run Traefik, so the record is public and the service answers only on
the tailnet (invariant 1 in
`docs/plans/active/2026-09-29-inference-platform-roadmap.md`, section 3).

## Why not `kubectl apply -k`

Testing a deploy by applying it to the live cluster bypasses the review the
rest of the workflow relies on, and anything left behind is then live
outside git's view. The preview in the gitops-change skill compares the
change with the cluster and writes nothing.

## Related documentation

- [Service skeleton](../../../../infrastructure/gitops/_templates/service/README.md): the template itself
- `.agents/skills/gitops-change/SKILL.md`: the preview, the pull request and the reconcile
- `.agents/skills/troubleshoot/SKILL.md`: a pod that does not start or a route that does not answer
- [GitOps Validation Guide](validation.md): verify Flux is healthy
- [Platform release process](../../operations/release-process.md): a hot-path or data-bearing change to an existing service
- [Authentik App Access](../../configuration/authentik-app-access.md): the auth decision table `auth.md` refers to
- [Capacity ledger](../../cluster/capacity.md): a line for every new workload
