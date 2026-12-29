---
name: gitops-change
description: Use when changing anything under infrastructure/gitops/ - an env var, resource limits, replicas, a probe, a NetworkPolicy, an Ingress, a HelmRelease value, a chart or image version, adding or removing a manifest - or when reverting such a change. Takes the change from the edit, through a preview of what Flux will apply, a pull request and the reconcile, to a verified result in the cluster.
---

# GitOps change

Change the cluster by changing git. Flux applies what is merged to `main`
and reverts what is not, so a change is made in a manifest, previewed,
reviewed in a pull request, and verified after Flux applies it.

## When to use

Any change to a file under `infrastructure/gitops/`, and any revert of one.

Something else applies when the change is one of these. Start there, and
come back here for the pull request:

- How a model is served in `vllm` (image, flags, model): `inference-release`.
- A model behind the AI gateway: `gateway-onboard`.
- Authentik in front of a service: `authentik-app`.
- A new service from plain manifests, or a namespace for one: `new-service`
  for the skeleton and what to fill in; this skill carries it to the
  cluster. A service installed from a Helm chart starts here.
- An agent's files under `infrastructure/gitops/apps/agents/`:
  `agent-onboard`. `just agent` writes them; they are never edited by hand.
- A Secret or a credential rotation: `sops-secret` for the encrypted file;
  this skill carries it to the cluster.

## Before you start

- What should be different in the cluster afterwards, stated so it can be
  checked: a field and its new value, an object that exists or is gone.
- The current state. Read the manifest, and the live object if they might
  differ:

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get <kind> <name> -n <namespace> -o yaml
  ```

- A branch from an up-to-date `main`.

## Steps

A skill that sends you here "from its preview step" has done steps 1 to 3
in its own way. Start at step 4, on a branch from an up-to-date `main`.

1. **Find the Flux Kustomization that owns the path.** It is the one to
   preview, reconcile and watch.

   | Path | Kustomization | Waits for |
   |---|---|---|
   | `infrastructure/gitops/infrastructure/` (all but the two below) | `infrastructure` | nothing |
   | `infrastructure/gitops/infrastructure/kyverno/policies/` | `agent-platform-policies` | `infrastructure` |
   | `infrastructure/gitops/infrastructure/tetragon/policies/` | `tetragon-policies` | `infrastructure` |
   | `infrastructure/gitops/apps/` (all but the rows below) | `apps` | `databases` |
   | `infrastructure/gitops/apps/databases/`, and the five directories it imports: `postgresql/`, `postgres-backup/`, `redis/`, `authentik-upgrade-rehearsal/`, `authentik-live-upgrade/` | `databases` | `infrastructure` |
   | `infrastructure/gitops/apps/keycloak/` | `keycloak` | `apps` |
   | `infrastructure/gitops/apps/agent-platform/workloads/` | `agent-platform-workloads` | `apps`, `keycloak` |
   | `infrastructure/gitops/flux-system/` | `flux-system` | nothing |

   The Kustomization's path is the directory in the left column that
   carries its name, whichever directory was edited: a change under
   `infrastructure/gitops/apps/postgresql/` is previewed with the path
   `./infrastructure/gitops/apps/databases`. A directory under `apps/` that
   neither `kustomization.yaml` lists is applied by nothing; `starbase2/`
   is paused that way.

2. **Make the edit.** Match the file's existing style and change only what
   the task needs.
   - Read [references/manifest-standards.md](references/manifest-standards.md)
     when adding or changing a workload, a Service, an Ingress or a
     NetworkPolicy.
   - Read [references/image-tags.md](references/image-tags.md) when changing
     an image tag or a chart version.
3. **Wire it in.** A new file is listed in the `kustomization.yaml` beside
   it, or Flux never sees it. A removed file is unlisted in the same change.
4. **Preview what Flux will apply.** Read-only, a few seconds:

   ```bash
   KUBECONFIG=/home/al/.kube/config flux diff kustomization <kustomization> --path ./<its path>
   ```

   It prints each object that would change, field by field, and exits 1
   when there is any difference. Read every line. It should show the
   change intended and nothing else; an object listed as deleted is about to
   be removed from the cluster.
5. **Update what describes the change.**
   - Requests, limits, replicas or placement changed: the line in
     `docs/infrastructure/cluster/capacity.md`.
   - How a service is authenticated changed: its row in
     `docs/infrastructure/configuration/authentik-app-access.md`.
   - A document states the old value: the document. `just drift` finds some
     of these; it does not find all.
6. **Run the gates:** `change-preflight`.
7. **Commit and open a pull request** when the operator has asked for one.
   The commit follows `.claude/rules/commits.md`; for a version change, put
   the old version in the message. The pull request says what will be
   different in the cluster and pastes the preview from step 4.
8. **After the operator merges, let Flux apply it.** Flux fetches `main`
   every minute and reconciles each Kustomization every ten. To not wait:

   ```bash
   just flux-reconcile-only <kustomization>
   ```

9. **Watch it land:**

   ```bash
   KUBECONFIG=/home/al/.kube/config flux get kustomizations -A
   KUBECONFIG=/home/al/.kube/config kubectl rollout status deployment/<name> -n <namespace> --timeout=10m
   ```

To undo a change, revert its commit on a branch and take the revert through
steps 4 to 9. Do not push a revert to `main`, and do not undo it by hand in
the cluster.

## Verify

- `just validate-flux` confirms convergence. Check the owning root's applied
  revision against the merge commit and inspect the HelmRelease.
- `just validate-cluster --quick` shows all desired replicas ready and ready
  Service backends. Partial availability still needs rollout verification.
- The thing stated in "Before you start" is now true in the cluster, read
  from the live object and not from the manifest.
- The workload is Ready, and running pods are new if the change needed a
  restart.
- A `cluster-health` pass is no worse than before the change.

## Approval points

- Opening the pull request, and merging it. The operator merges.
- A preview that deletes anything holding data: a PersistentVolumeClaim, a
  StatefulSet, a namespace. Stop and show the preview.
- Any change in `vllm` that replaces an engine or broker pod. Ask before it
  merges; the engines take minutes to load.
- A change under `flux-system/`, to a Kyverno policy, or to a namespace's
  default-deny policy.
- Forcing a field Flux cannot change in place (see Gotchas).

## Hand off

- Before the commit: `change-preflight`.
- After Flux has applied it: `cluster-health`, with the merged commit.
- If it did not apply or the workload did not come up: `troubleshoot`, with
  the Kustomization's status message.

## Gotchas

- Every Kustomization has `prune: true`. Removing an object from git, or
  unlisting its file, deletes it from the cluster. For a claim that is the
  data. The few objects that must survive carry the annotation
  `kustomize.toolkit.fluxcd.io/prune: disabled`.
- The preview compares git with the live cluster, so it also shows
  differences that were there before the change. When a line is not yours,
  run the same command on `main` to confirm, and report it instead of
  folding a fix into this change. One standing case: the `database`
  Namespace is declared in two Kustomizations, and each shows the other's
  labels as drift.
- Any commit to `main` re-reconciles every Kustomization, whatever it
  touched. A Kustomization that is briefly not ready after a merge is
  usually that, not the change.
- The databases, keycloak and agent-platform workloads directories sit
  under `infrastructure/gitops/apps/` and are their own Kustomizations.
  They are not listed in `infrastructure/gitops/apps/kustomization.yaml`
  and must not be added to it. Neither are the five directories the
  databases one imports. Previewing one of those under `apps` shows no
  change, which reads as a change that does nothing.
- Do not test with `kubectl apply -k` against the cluster. It bypasses the
  review, and whatever it creates lives outside git until someone finds it.
- A value read from a Secret or ConfigMap as an env var does not reach a
  running pod. The workload needs the `reloader.stakater.com/auto: "true"`
  annotation, or its pod replaced.
- A Deployment with the `Recreate` strategy is down between the old pod
  stopping and the new one becoming Ready, on every change to its pod
  template.
- Some fields cannot be changed in place: a Deployment's selector, a Job's
  template, a StatefulSet's volume claim templates. Flux reports `field is
  immutable` and stops. The fix is a new object name or a deliberate delete,
  and the delete is the operator's.
- `kubectl rollout restart`, `kubectl edit` and `kubectl patch` on anything
  Flux manages are undone within ten minutes.
