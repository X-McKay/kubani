# Pods

Read this when a pod is crashing, Pending, failing to pull its image, or
listed in a state other than Running or Completed.

## Diagnostics

```bash
KUBECONFIG=/home/al/.kube/config kubectl get pods -n <namespace> -o wide
KUBECONFIG=/home/al/.kube/config kubectl describe pod -n <namespace> <pod>
KUBECONFIG=/home/al/.kube/config kubectl logs -n <namespace> <pod> --tail=100
KUBECONFIG=/home/al/.kube/config kubectl logs -n <namespace> <pod> --previous
KUBECONFIG=/home/al/.kube/config kubectl get events -n <namespace> --sort-by=.lastTimestamp | tail -20
KUBECONFIG=/home/al/.kube/config kubectl top pods -n <namespace>
```

The Events at the end of `describe pod` usually name the cause. `--previous`
shows the log of the container that crashed, which is the one that matters
in a crash loop.

## Known causes

| State | Usual cause | Look at |
|---|---|---|
| `Pending` | No node satisfies the requests, the `topology.kubani.io/` selector or a taint; or its volume is not bound | Events; `just capacity`; the storage reference |
| `ImagePullBackOff` | The tag does not exist, the registry is unreachable, or node DNS is failing | Events for the exact error; the network reference when it is a DNS error |
| `ImagePullBackOff` on a Bitnami chart's image, `not found` | Bitnami no longer publishes versioned tags on docker.io, and the chart's default tag is one of them | Keep the explicit image tag override on every Bitnami HelmRelease; restore it in git if a change dropped it |
| `CrashLoopBackOff` | The process exits: bad configuration, a missing Secret key, a dependency it cannot reach | `logs --previous` |
| `CreateContainerConfigError` | A Secret or ConfigMap key the pod references does not exist | Events; the GitOps reference for a Secret that did not decrypt |
| `OOMKilled` in last state | The memory limit is below what the process uses | `describe pod`; raise the limit in git and the capacity ledger with it |
| `Unknown`, `ContainerStatusUnknown` | A node may have gone away | Run `just validate-cluster --quick` to verify replacement ownership, Ready pods and backends |
| `UnexpectedAdmissionError` | The kubelet refused the pod at start, typically a GPU pod admitted before the device plugin was ready after a node restart. The Deployment retried | The Deployment's ready count |
| Running but not Ready | The readiness probe fails: still starting, or a dependency is down | `describe pod` for the probe failure |
| An image that starts on one node and not on sparky | Wrong architecture or CUDA variant for the GB10 | `just inference-preflight <image>`; `.agents/skills/gitops-change/references/image-tags.md` |

## Fix routes

- Configuration, limits, selectors and image tags are fixed in git.
- A stuck pod of an otherwise healthy Deployment: delete the pod. Never
  `kubectl rollout restart` a Flux-managed workload; Flux removes the
  annotation it adds and the replacement pod is killed mid-start.
- Only treat failed records as historical after proving replacement capacity. Removing them is a delete in that
  namespace, so it follows the same approval as any other write there.
- Env values from a Secret do not reload. After a Secret changes, the pod
  has to be replaced to see the new value.
