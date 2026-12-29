---
name: new-service
description: Use when adding a new service or workload to the cluster - deploying a new app, standing up an HTTP service behind Traefik, scaffolding manifests with just new-service, or creating a namespace for one. Covers the scaffold, what to fill in and what to delete, the namespace and its default-deny policy, node placement and capacity, the network paths, the auth decision and the checks before the pull request, then hands the change to gitops-change.
---

# New service

A new service starts from the skeleton, which already carries limits, a
restricted security context, probes and network policies. The work is the
handful of decisions the skeleton cannot make, and deleting what the service
does not need.

## When to use

- A new Deployment that this repository will own under
  `infrastructure/gitops/apps/`.
- The namespace for one, when it does not exist yet.

Something else applies when:

- The service exists and is being changed: `gitops-change`.
- It is installed from a Helm chart: `gitops-change`, with its manifest
  standards reference. The skeleton is for plain manifests.
- It is a model behind the AI gateway: `gateway-onboard`.
- It is an agent on the agent platform: `agent-onboard`.
- The image does not exist yet. Building and pushing it belongs to the
  workstream that owns the code; this repository deploys an image that exists.

## Before you start

- **The name.** Lower case, digits and hyphens. It becomes the directory,
  the label, the Service and the hostname `<name>.almckay.io`.
- **The namespace, and whether it exists.**

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get namespace <namespace>
  git grep -n "name: <namespace>$" -- 'infrastructure/gitops/**/namespace*.yaml'
  ```

  Join an existing namespace only when the service belongs with what is
  there: it shares that namespace's default-deny policy and can reach every
  pod in it.
- **The image**, pushed and pinned by digest or CI sha tag.
- **What the container needs**: its port, its health paths, the numeric user
  it runs as, and a first estimate of CPU and memory.
- **Room on the node.** Run `just capacity` and read rig0's headroom for
  new services. Stop on exit 1 (breach) or 2 (incomplete evidence).
- **Who calls it and how they authenticate.** Pick the row of the decision
  table in `.claude/rules/auth.md` before there is an Ingress.

## Steps

1. Scaffold:

   ```bash
   just new-service <name> <namespace>
   ```

   It writes `infrastructure/gitops/apps/<name>/` and refuses if that exists.
   Nothing lists the directory yet, so Flux does not apply it.

2. Settle the namespace.
   - New: list `namespace.yaml` first under `resources:` in the service's
     `kustomization.yaml`, and add the namespace to the inventory in
     `.claude/rules/gitops.md`.
   - Existing: delete `namespace.yaml`.

3. Fill in `deployment.yaml` and delete the files the service does not use.
   Read [references/checklist.md](references/checklist.md): it goes file by
   file through what to set and when to delete.

4. Add one NetworkPolicy for each path to or from another namespace, and its
   counterpart on the other side. The skeleton lets the pod reach DNS and
   its own namespace and nothing else.

5. Put configuration in a ConfigMap and credentials in an encrypted Secret,
   which is `sops-secret`.

6. Fill in `auth.md` with the chosen row, and for a browser sign-in follow
   `authentik-app`. Add the hostname's row to the auth inventory in
   `docs/infrastructure/configuration/authentik-app-access.md`.

7. List the directory in `infrastructure/gitops/apps/kustomization.yaml`.

8. Add the workload's line to `docs/infrastructure/cluster/capacity.md`:
   requests, limits and node. For a monitored service add its tier, workload
   and expected Service in `infrastructure/scripts/cluster_inventory.py`
   and update `docs/infrastructure/cluster/cluster-stability.md`.

9. Confirm no placeholder is left. This prints nothing. The new files are
   not tracked yet, and `--untracked` is what makes git search them:

   ```bash
   git grep --untracked -n -e REPLACE_ME -e SERVICE_ -- infrastructure/gitops/apps/<name> ':!*.md'
   ```

10. Follow `gitops-change` from its preview step. The owning Flux
    Kustomization is `apps`.

## Verify

Before the pull request:

- Step 9 prints nothing and `auth.md` has no placeholder row.
- The preview lists each object of the service as `created` and nothing else
  of the service's. For a new namespace see Gotchas.

After Flux has applied it:

```bash
KUBECONFIG=/home/al/.kube/config kubectl rollout status deployment/<name> -n <namespace> --timeout=10m
KUBECONFIG=/home/al/.kube/config kubectl get pods -n <namespace> -l app.kubernetes.io/name=<name> -o wide
KUBECONFIG=/home/al/.kube/config kubectl get endpointslices,ingress,certificate -n <namespace>
```

- The pod is Ready on rig0, the Service has a ready, non-terminating backend,
  and the certificate is Ready.
- From a machine on the tailnet, `https://<name>.almckay.io` answers, and
  answers as the auth row says (a redirect to sign-in, or a 401 without a
  key).
- `just drift` reports nothing for the service, and `just capacity` shows
  rig0 under its ceiling.

## Approval points

- A new namespace.
- A new hostname. ExternalDNS publishes the record in public DNS, so the
  name is visible to anyone even though the service answers only on the
  tailnet.
- A rule added to another namespace's policies so the service can reach
  something there, a database above all.
- A workload on sparky, or anything in `vllm`.
- A service that cannot meet the restricted security context.
- Opening and merging the pull request.

## Hand off

- For credentials: `sops-secret`.
- For the auth row: `authentik-app` for a browser sign-in.
- With the manifests ready: `gitops-change`, from its preview step.
- After the merge: `cluster-health`. If the pod or the route fails:
  `troubleshoot`.

## Gotchas

- For a new namespace the preview shows `Namespace/<namespace> created` and
  then `namespaces "<namespace>" not found` for everything inside it, and
  exits 2. That is the preview's limit: it cannot check an object against
  a namespace that does not exist. Flux applies a Namespace before the objects in it
  when one Kustomization holds both.
- A policy for a new namespace must not go under
  `infrastructure/gitops/infrastructure/networking/`. The `infrastructure`
  Kustomization would fail on a namespace that `apps` has not created yet,
  and `apps` runs only after `infrastructure` has succeeded.
- A NetworkPolicy named like a namespace's shared one (`allow-traefik-ingress`,
  `allow-dns-egress`, `allow-same-namespace`) replaces it and cuts off the
  other services there. The skeleton prefixes every policy with the
  service's name; keep the prefix on any you add.
- `topology.kubani.io/usage-class: general` also matches the control plane
  node. The skeleton selects `topology.kubani.io/role: platform`, which is
  rig0.
- A PodDisruptionBudget with `minAvailable: 1` on a single replica blocks
  every node drain. Delete `pdb.yaml` unless the service runs two or more.
- Nothing checks for `REPLACE_ME`. The hooks, the build and the preview all
  pass with the placeholder image, and the pod then fails to pull.
- A service with no allow rule for a path is unreachable, and that looks
  like a DNS or Traefik fault.
- A Namespace declared in two directories is applied by two owners and shows
  as standing drift, as `database` does today.
