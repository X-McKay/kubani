---
name: host-maintenance
description: Use when planning or running a DGX OS, driver or kernel update on sparky, the GPU node that serves vLLM, or any host change there that needs a reboot. Covers the checks before the window (what on the node exists nowhere else, the image cache, key material, the driver branch), the cordon, the operator's steps on the host, the order the engines come back in, and the drift benchmark afterwards.
---

# Host maintenance

sparky is the only GPU node. A window on it takes every model down, there is
no spare, and undoing a DGX OS or driver update means reimaging the node. So
everything that can be checked is checked before the reboot. The operator
runs the window; an agent prepares it and verifies it.

## When to use

- A DGX OS, NVIDIA driver or kernel update on sparky.
- Any other change on sparky that needs a reboot.

Something else applies when:

- The change is the vLLM image or a serve flag: `inference-release`.
- The node is another one. `just node-maintenance <host> pre` works for any
  host, but the checks below are sparky's.
- The change is to what Ansible manages on the node, or the node is being
  joined again after a reimage: `host-provision`.

## Before you start

Read-only, and safe to run days ahead:

- **What on the node exists nowhere else.** The volumes bound to sparky:

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get pv -o json | jq -r '.items[]
    | select(.spec.nodeAffinity.required.nodeSelectorTerms[]?.matchExpressions[]?.values[]? == "sparky")
    | [.spec.claimRef.namespace, .spec.claimRef.name, .spec.capacity.storage] | @tsv'
  ```

  `model-storage` holds every model's weights and is local to the node. The
  engines run offline and cannot download them again. Before a window that
  could end in a reimage, the operator confirms where a second copy of each
  served model is. The two cache volumes are disposable.
- **Key material on the node.**

  ```bash
  ssh sparky 'test -f ~/git/kubani/age.key && echo "age.key FOUND" || echo "no age.key"; test -f ~/.kube/config && echo "kubeconfig FOUND" || echo "no kubeconfig"'
  ```

  The age key never belongs on the node. A kubeconfig is there for the
  scheduled audit's runner
  (`docs/infrastructure/operations/scheduled-audit.md`), so whether it stays
  is the operator's decision. Do not read either file.
- **The driver branch and the boot target.**

  ```bash
  ssh sparky 'nvidia-smi --query-gpu=driver_version --format=csv,noheader; uname -r; systemctl get-default; apt-mark showhold'
  ```

- **The image cache.** If the engines will come back on an image that is not
  on the node, pull it ahead with `just inference-preflight <image>`.
- **The starting point.** `just capacity`, and the current baseline in
  `docs/infrastructure/inference/benchmarks/main/BASELINE`.

## Steps

1. Agree the window with the operator. Every model is down from the reboot
   until the engines have loaded again.

2. The operator starts it. This runs the checks again and cordons the node;
   it does not drain it:

   ```bash
   just node-maintenance sparky pre
   ```

3. The operator, on the host:
   - Updates packages on the 580 driver branch only. Confirm no 590 package
     is about to be installed before the upgrade.
   - Sets the text console as the boot target, so no desktop session holds
     GPU memory: `systemctl set-default multi-user.target`.
   - Reboots.

4. The operator, once the host is back. This uncordons the node, waits for
   it to be Ready, and waits for the fast engine and then the main engine:

   ```bash
   just node-maintenance sparky post
   ```

5. Verify, in the order under Verify.

6. Run the drift benchmark and compare it with the baseline. Never promote
   it:

   ```bash
   just inference-bench main drift-<YYYYMMDD>
   just inference-compare main docs/infrastructure/inference/benchmarks/main/<result>.json
   ```

7. Run `just drift`. A host update is the kind of change that leaves a stale
   fact in the capacity ledger or a troubleshooting page without touching a
   manifest.

8. For the seven days after, treat an engine stall or an Xid line in the
   kernel log as caused by the window until shown otherwise.

## Verify

1. On the node: the driver version is the intended one and no fault is
   reported at idle.

   ```bash
   ssh sparky 'nvidia-smi; journalctl -k -b | grep -iE "xid|nvrm" | tail -20'
   ```

2. The fast model answers a real completion, then the main model, then the
   embeddings model:

   ```bash
   for host in llm-fast llm; do
     curl -sk -m 300 https://$host.almckay.io/v1/chat/completions -H 'Content-Type: application/json' \
       -d '{"model":"x","messages":[{"role":"user","content":"Say OK"}],"max_tokens":20}' \
       | jq -c '{model, tokens: .usage.completion_tokens}'
   done
   ```

   The embeddings engine wants its served name:

   ```bash
   name=$(curl -sk -m 30 https://embeddings.almckay.io/v1/models | jq -r '.data[0].id')
   curl -sk -m 120 https://embeddings.almckay.io/v1/embeddings -H 'Content-Type: application/json' \
     -d "{\"model\":\"$name\",\"input\":\"ok\"}" | jq -c '{model, dims: (.data[0].embedding | length)}'
   ```

3. The drift comparison is PASS. A WARN or FAIL means the platform changed
   underneath the deployment and is investigated before the window is
   called done.

4. `just capacity` has fresh readings within budget and enough host memory.
   Confirm that the node is schedulable.

   ```bash
   KUBECONFIG=/home/al/.kube/config kubectl get node sparky
   ```

## Approval points

Every step that changes the host or the node is the operator's:

- The window itself.
- `just node-maintenance sparky pre` and `post`: they cordon and uncordon.
- The package update, the boot target and the reboot.
- Removing key material from the node.
- Restarting an engine that did not come back.
- Opening and merging a pull request for anything `just drift` turns up.

An agent runs the read-only checks, the completions, the benchmark and
`just drift`.

## Hand off

- If an engine does not come back or wedges: `incident-capture`.
- If the drift comparison is not PASS: `inference-release`, whose process
  the comparison belongs to.
- When the window is done: `cluster-health`.
- If the node comes back NotReady or pods do not schedule: `troubleshoot`.

## Gotchas

- There is no rollback. By the time something looks wrong after the reboot,
  the way back is a reimage and a restore of the weights.
- The 590 driver branch deadlocks CUDA graph capture on this GPU. A package
  manager can pull it in as a dependency of something else.
- The manifests declare a NAS volume for models, `nas-model-storage`, and no
  pod mounts it. Do not count it as the second copy without looking inside
  it.
- A node that is Ready shows that the kubelet talks to the API server. It
  does not show that the driver works. Only a completion does.
- Every engine starts as soon as the node is back. The post step waits for
  the fast engine and then the main one, and nothing holds the main engine
  back when the fast one fails. Tell the operator at once if the fast
  engine does not come up.
- Draining adds a pod cycle for nothing: the engines use `Recreate` and stop
  with the reboot anyway.
- `just inference-restart` restarts the engine. It is not a check; use the
  completions above.
- After a node restart the `vllm` Deployments can keep records of pods that
  never started (`UnexpectedAdmissionError`). They are harmless and clutter
  the pod list.
