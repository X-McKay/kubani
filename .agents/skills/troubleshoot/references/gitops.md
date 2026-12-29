# GitOps

Read this when Flux is not applying a change, a Kustomization or HelmRelease
is not ready, or a Secret has not appeared in the cluster.

Flux fetches `main` every minute and reconciles each Kustomization every ten.
They depend on each other in this order, so a failure early blocks what
follows:

```text
infrastructure → databases → apps → keycloak → agent-platform-workloads
infrastructure → agent-platform-policies
infrastructure → tetragon-policies
```

## Diagnostics

```bash
KUBECONFIG=/home/al/.kube/config flux get kustomizations -A
KUBECONFIG=/home/al/.kube/config flux get helmreleases -A
KUBECONFIG=/home/al/.kube/config flux get sources all -A
KUBECONFIG=/home/al/.kube/config kubectl describe kustomization <name> -n flux-system | tail -30
KUBECONFIG=/home/al/.kube/config kubectl logs -n flux-system -l app=kustomize-controller --tail=50
KUBECONFIG=/home/al/.kube/config kubectl logs -n flux-system -l app=source-controller --tail=30
KUBECONFIG=/home/al/.kube/config kubectl logs -n flux-system -l app=helm-controller --tail=50
git log --oneline -5 origin/main
```

`just validate-flux` checks every root, dependencies, health checks and
HelmReleases. Compare applied revisions within a source. A Ready root alone
cannot clear a failed release. `just validate-gitops-build` builds every root locally, which shows
a kustomize error without the cluster.

## Known causes

| Symptom | Cause | Fix |
|---|---|---|
| A Kustomization is not ready, minutes after any commit to `main` | A reconciliation window. Every commit re-reconciles every Kustomization, whatever it touched; `apps` is last to go green | Wait. Compare the applied revision with `origin/main` before investigating |
| The merged change is not in the cluster, and the applied revision is old | Flux has not fetched or reconciled yet | `just flux-reconcile-only <kustomization>` |
| `kustomize build failed` | A manifest or `kustomization.yaml` in that root is invalid, or lists a file that does not exist | `just validate-gitops-build` names the root and the error; fix in git |
| `dependency ... is not ready` | The Kustomization named is the one that is failing | Diagnose that one |
| A Kustomization stuck on a health check | A workload it waits for is not ready | The pods reference, for that workload |
| A Secret is missing or stale in its namespace | The file was not listed in `kustomization.yaml`, or decryption failed | The Kustomization's status message; `docs/infrastructure/configuration/secrets.md`, "Troubleshooting" |
| A HelmRelease failing with `upgrade retries exhausted` | The chart upgrade failed and Flux stopped retrying | The helm-controller log for the first error; fix the values in git, then reconcile |
| A live edit keeps disappearing | Flux reverts anything that differs from git | Make the change in git |
| A restart by annotation is undone and the new pod dies | `kubectl rollout restart` on a Flux-managed workload | Delete the pod instead |

## Fix routes

- The fix is in git, checked with `just validate-gitops-build`, and goes
  through a pull request.
- `just flux-reconcile-only <kustomization>` and `just flux-reconcile` only
  ask Flux to do sooner what it would do anyway. They are safe to run.
- A Kustomization or HelmRelease is never suspended, deleted or edited live
  to get past an error. `flux-system` is the operator's.
- To undo a change, revert its commit in a pull request. Do not push a
  revert straight to `main`.
