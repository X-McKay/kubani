---
name: incident-capture
description: Use before restarting a stalled, wedged or crashed vLLM engine, and any time evidence of an inference incident has to be saved before a restart destroys it. Covers the capture command, checking that the bundle holds the running pod's log, the restart that follows, and turning the bundle into a troubleshooting record.
---

# Incident capture

A restart destroys the evidence. The first main-engine stall was recycled
before anyone looked, and only a hypothesis was left. So the order is fixed:
capture, then restart.

## When to use

- An engine hangs, crashes or serves garbage, and it is about to be
  restarted.
- A benchmark soak reported a stall.

Something else applies when:

- It is not yet clear the engine is the fault: `troubleshoot`, whose
  inference reference says how to recognise a wedged engine.
- The fault is elsewhere in the cluster. This capture covers the `vllm`
  namespace and sparky's GPU only.
- It is the embeddings engine. The recipes take `main` or `fast` only. Save
  the pod's log and description by hand, and ask the operator before the
  pod is deleted.

## Before you start

- **Which engine**: `main` or `fast`.
- **Nothing has been restarted yet.** If something has, capture anyway and
  say so in the record.

## Steps

1. Capture. It changes nothing on the cluster and takes under a minute:

   ```bash
   just incident-capture <engine>
   ```

   It prints the bundle directory, under `~/kubani-forensics/`.

2. Read `NOTES.txt` in the bundle. A `WARN` line names a piece that was not
   captured. Confirm the two that matter most:
   - `engine-describe.txt` describes a pod whose status is `Running`.
   - `engine-log.txt` holds log lines, not an error.

3. Tell the operator what the bundle shows, then ask before restarting.

4. Restart, which deletes the pod, waits for the rollout and ends with one
   real completion through the broker:

   ```bash
   just inference-restart <engine>
   ```

5. Finish `record.md` in the bundle while the incident is fresh: how to
   recognise the fault, what was captured, and why the cluster did not heal
   itself.

6. A fault seen for the first time becomes a page in
   `docs/troubleshooting/`, written from the record. A recurrence adds its
   date and what differed to the existing page.

## Verify

- The bundle directory exists and step 2 held.
- `just inference-restart` ended with `engine <engine> ... is serving.`
- `record.md` has its "why the cluster did not heal itself" section filled
  in. The incident is not closed while that is empty.

## Approval points

- The restart. It takes the engine down for about five minutes on the main
  model.
- Each additional restart in the same incident needs fresh approval
  from the operator. The previous approval covered one restart.
- Opening and merging the pull request that publishes the troubleshooting
  page.

## Hand off

- If the cause is still unknown after the restart: `troubleshoot`.
- If a serving change caused it: `inference-release`, to revert the stage.
- To publish the troubleshooting page: `change-preflight`.

## Gotchas

- The bundle stays outside the repository. Only the finished page goes in.
- A wedged engine's pod is `Running` and passes its health check. The
  capture is still worth taking: the log, the metrics and the kernel's Xid
  lines are what tell a wedge from a slow request.
- `--no-capture` on the restart is for a second attempt in one incident. It
  is not a way to skip the first capture.
- With no time at all, the capture is still under a minute. Zero evidence
  costs more than that.
- The GPU part comes over SSH to sparky. If SSH fails the bundle says
  `SKIP` and has no `nvidia-smi.txt` or `kernel-xid.txt`; get them by hand
  before the restart if the node is reachable another way.
- Never `kubectl rollout restart` an engine. Flux reverts it during the
  weight load and doubles the outage.
