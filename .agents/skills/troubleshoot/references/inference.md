# Inference and GPU

Read this when completions hang or are slow, an engine will not start, or
the GPU reports faults.

Three vLLM engines run on sparky, a GB10: main, fast and embeddings. Each is
a Deployment with the `Recreate` strategy in the `vllm` namespace. Two
brokers on rig0, `gpu-broker` and `gpu-broker-main`, sit in front of the
fast and main engines and put an idle engine to sleep.

## Recognise a wedged engine first

| Signal | Wedged engine | Healthy |
|---|---|---|
| `GET /v1/models` | 200 | 200 |
| `POST /v1/chat/completions` | Hangs until the client times out | 1 to 5 s |
| `/health` | Stays 200 | 200 |
| `vllm:num_requests_running` in `/metrics` | Stuck above zero, never drains | Rises and falls |
| Engine log statistics line | Stops, or shows throughput 0.0 with requests running | Every 10 s while busy |
| `nvidia-smi` on sparky | About 96% utilisation at about 19 W. Not reliable alone | Tracks load |
| The fast model on the same GPU | Still answers | Answers |

`/v1/models` and `/health` answering is never proof that the engine serves.
The fast model answering rules out a hung GPU and narrows it to the main
engine. The alert for this is `VllmEngineStall`.

If the engine is wedged, stop diagnosing and go to the incident-capture
skill: capture, then `just inference-restart <engine>`. Never restart first.

## Diagnostics

```bash
KUBECONFIG=/home/al/.kube/config kubectl get deploy,pods -n vllm -o wide
KUBECONFIG=/home/al/.kube/config kubectl describe pod -n vllm <pod> | tail -30
KUBECONFIG=/home/al/.kube/config kubectl logs -n vllm <pod> --tail=100
KUBECONFIG=/home/al/.kube/config kubectl logs -n vllm deploy/gpu-broker-main --tail=50   # gpu-broker for fast
KUBECONFIG=/home/al/.kube/config kubectl top pods -n vllm
KUBECONFIG=/home/al/.kube/config kubectl get pods -n gpu-operator

# GPU fault history, on the node
ssh sparky 'journalctl -k -b | grep -i -E "xid|nvrm" | tail -20'
```

`just alerts` shows whether `VllmEngineStall` is firing. `just capacity`
shows sparky's memory against its ceiling.

## Known causes

| Symptom | Cause | Fix |
|---|---|---|
| Completions hang, health checks pass | The engine core is wedged in a CUDA kernel | Capture, then restart; `docs/troubleshooting/vllm-main-engine-hang-gb10.md` |
| The first request after a quiet period is slow, later ones are normal | The broker put the engine to sleep and it is waking | Nothing. It is the design; `infrastructure/gitops/apps/vllm/broker-config.yaml` holds the settings |
| Engine pod crashes on import, for example `torchvision::nms does not exist` | The image's CUDA variant does not match the node | `just inference-preflight <image>` before any tag reaches a manifest; `.agents/skills/gitops-change/references/image-tags.md` |
| Engine exits on an unknown flag | The flag is not in this build, whatever the upstream documentation says | The same preflight, with `--flag` |
| Engine starts and cannot load the model | The model volume is empty or the path is wrong | The storage reference; the model's release manifest under `infrastructure/registry/models/` |
| CUDA out of memory at start | The engines' memory shares together exceed the GPU | The engine flags in git; this is a serving change and follows the inference-release skill |
| Extra pod records in `Unknown` or `UnexpectedAdmissionError` | Leftovers of a sparky restart | The pods reference. Harmless |
| Inference slower than it was | A change to the image, flags or model, or a host update | Measure before guessing: the inference-release skill's benchmark and compare |
| `Xid` lines in the kernel log | A GPU fault. `Xid 13` accompanied the recorded stall | Record it with the capture; repeated faults are the operator's to pursue |

## Fix routes

- Anything that takes an engine or the broker down needs the operator's
  word first, including deleting an engine pod.
- Restart with `just inference-restart <engine>`, which deletes the pod and
  checks a real completion. Never `kubectl rollout restart`: Flux reverts
  it and kills the replacement during its weight load.
- Images, flags and models change only through the inference-release skill,
  with a benchmark before and after.
