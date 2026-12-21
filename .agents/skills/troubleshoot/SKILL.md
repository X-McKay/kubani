---
name: troubleshoot
description: Use when something in the cluster is failing and the cause is not yet known - a node NotReady, a pod crashing or Pending, a service unreachable, DNS failing, Flux not applying a change, a certificate not issuing, a volume not mounting, inference slow or hanging - or when cluster-health reported a failure. Finds the cause from evidence, applies the fix by the right route, and records anything new.
---

# Troubleshoot

Find the cause from evidence before changing anything, fix it by the route
that Flux will not undo, and write down what was new. Diagnosis reads only;
the fix is where the care goes.

## When to use

Something is failing and the cause is not known: reported by a person, by an
alert, or by `cluster-health`.

Something else applies when:

- Nothing specific is failing yet and the question is "is it healthy": use
  `cluster-health` first.
- A vLLM engine is hanging or has crashed: use `incident-capture` before
  anything restarts it. The evidence is gone after a restart.

## Before you start

- The symptom in the reporter's words, and when it started.
- A kubeconfig for the cluster: `KUBECONFIG=/home/al/.kube/config`.
- `just cluster-identity` passes, so the evidence is about this cluster.

## Steps

1. **Size it.** One pod, one service, one node, or everything? A
   `cluster-health` pass answers this if one has not been run.
2. **Ask what changed.** Most failures follow a change:

   ```bash
   git log --oneline -10 origin/main
   KUBECONFIG=/home/al/.kube/config flux get kustomizations -A
   KUBECONFIG=/home/al/.kube/config kubectl get nodes -o wide
   ```

   A commit in the last few minutes means Flux may still be reconciling; see
   the GitOps reference before investigating anything else. A node younger
   than the failure means it restarted.
3. **Pick the area and read its reference.** Each holds the diagnostics to
   run and the causes already known here.

   | Symptom | Reference |
   |---|---|
   | Node NotReady, unreachable or under pressure | [references/nodes.md](references/nodes.md) |
   | Pod crashing, Pending, not pulling, or listed in an odd state | [references/pods.md](references/pods.md) |
   | Service unreachable, DNS failing, traffic between pods dropped | [references/network.md](references/network.md) |
   | Flux not applying, a HelmRelease failing, a Secret not appearing | [references/gitops.md](references/gitops.md) |
   | Certificate not Ready, wrong certificate served | [references/tls.md](references/tls.md) |
   | Volume Pending, mount failing, pod tied to a lost node | [references/storage.md](references/storage.md) |
   | Completions hang or slow, GPU faults, engine will not start | [references/inference.md](references/inference.md) |

4. **Run the diagnostics and state the cause.** Write the cause as a claim
   with the evidence for it ("X is failing because Y; the log line is Z")
   before fixing anything. If the evidence does not single out a cause, say
   so and say what would.
5. **Check whether it is already known.** `docs/troubleshooting/` holds the
   written incidents; each reference lists the causes seen before.
6. **Fix it by the right route.**

   | The cause is | The fix is |
   |---|---|
   | A manifest, value or policy in git | A change in `infrastructure/gitops/` and a pull request. Not `kubectl edit` or `kubectl patch`: Flux reverts them within ten minutes |
   | A recent commit | A revert of that commit, as a pull request |
   | Flux has not picked up a merged change | `just flux-reconcile-only <kustomization>` |
   | A stuck pod of a healthy Deployment | Delete the pod and let the Deployment replace it. Never `kubectl rollout restart` on a Flux-managed workload |
   | A wedged vLLM engine | `just inference-restart <engine>`, after the capture |
   | Host state: K3s, Tailscale, routes, firewall | The operator's command on that host. Hand it over with the evidence |

7. **Confirm the symptom is gone**, by the same check that showed it, then
   by a `cluster-health` pass.
8. **Record what was new.** If the cause is not in a reference or under
   `docs/troubleshooting/`, write it up from
   `docs/troubleshooting/_template.md`, add it to
   `docs/troubleshooting/README.md`, and add a row to the known causes of
   the area's reference.

## Verify

- The cause is stated with the evidence that shows it, not inferred from the
  fix having worked.
- The check that showed the symptom now passes.
- Nothing else broke: the `cluster-health` report is no worse than before.
- A new cause is written down.

## Approval points

Ask the operator before any of these, with the evidence and the exact
command:

- Anything that takes a vLLM engine or the GPU broker down, including a pod
  delete in `vllm`.
- Restarting K3s, Tailscale or any other host service, and any host reboot.
  rig0 is the operator's workstation as well as a node.
- A write in `kube-system`, `flux-system`, `database`, `cache`,
  `longhorn-system`, `monitoring`, `registry`, `ai-gateway` or `kyverno`,
  including deleting a pod there.
- Deleting a PersistentVolumeClaim, a volume or a namespace.
- Opening the pull request for the fix, and merging it.

Reading is never an approval point, with one exception: do not print the
value of a Secret to find out whether it is right. Compare its keys and its
age, or ask.

## Hand off

- The fix is a change in the repository: `change-preflight`, then a pull
  request.
- A vLLM engine has to be restarted: `incident-capture` first.
- The fix is applied: `cluster-health`, to confirm it and that nothing else
  moved.

## Gotchas

- An answering `/health` or `/v1/models` is not proof that a service works.
  A wedged vLLM engine answers both. Test what the user does.
- A pod in `Unknown`, `ContainerStatusUnknown` or
  `UnexpectedAdmissionError` is usually the leftover record of a pod that
  died with a node restart. Check the Deployment's ready count before
  chasing it.
- When a service is unreachable, read the namespace's NetworkPolicy before
  suspecting DNS or Traefik. Every operational namespace denies ingress by
  default.
- `[UFW BLOCK] IN=cni0 OUT=flannel.1` lines in the kernel log are benign and
  are not a DNS cause. `docs/troubleshooting/ufw-block-logs-for-pod-traffic.md`
  explains why, and why packet counters on these hosts cannot be trusted.
- A fix that "worked" by hand and is not in git will be undone by Flux, or
  by the next restart. If it is not in a pull request it is not fixed.
- Do not fix two things at once. One change, one check, so the cause that
  was claimed is the cause that was shown.
