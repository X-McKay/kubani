---
name: inference-release
description: Use when changing how a model is served in the vllm namespace - bumping the vLLM image, adding or changing vllm serve flags (MoE or attention backend, cudagraph, KV dtype, max-num-seqs), editing model-config, adding or swapping a model - or when inference seems slower than it used to be, or when asked to benchmark TTFT, tok/s or sleep/wake latency. Covers the change record, the image preflight, the baseline, one stage at a time through GitOps, the benchmark and the PASS, WARN or FAIL decision.
---

# Inference release

A serving change is kept or reverted on a measurement. The same harness and
profile run before and after, and the comparison decides. This measures the
deployment (time to first token, inter-token latency, throughput, sleep and
wake, stability), not the quality of the model's answers.

The reasoning behind the process, the suites and the thresholds are in
`docs/infrastructure/inference/release-process.md`.

## When to use

- The vLLM image, a serve flag, a `model-config` value or the model changes.
- Inference seems slower, or a benchmark is asked for.
- A drift run is due: after a host change on sparky, and monthly otherwise
  (`just inference-bench main drift-<YYYYMM>`).

Something else applies when:

- Inference is slow and nothing is known to have changed: `troubleshoot`
  first, to rule out a wedged or sleeping engine, then back here to measure.
- An engine is stalled or crashed: `incident-capture`, then the restart.
- The change is the node's OS, driver or kernel: `host-maintenance`.
- The change is only at the gateway (a route, a timeout, the default
  group): `gateway-onboard`.

## Before you start

- **Capacity.** `just capacity`, and read sparky's row. A stage on a node
  already over its ceiling is not a clean measurement and risks an eviction
  during the rollout. Stop on exit 1 (breach) or 2 (incomplete).
  Also verify sparky's host available memory against its unified-memory
  floor in `docs/infrastructure/cluster/capacity.md` if unknown.
- **One variable.** An image bump and a flag change are two stages, each
  compared with the stage before it.
- **A quiet GPU.** No fine-tuning and no load on the other engine while a
  benchmark runs.
- **The running configuration**, to compare with the baseline's:

  ```bash
  cat docs/infrastructure/inference/benchmarks/<profile>/BASELINE
  ```

  The baseline is stale when its `meta.image` or `meta.args` differ from
  what is running.

## Steps

1. Write the change record,
   `docs/infrastructure/inference/releases/<YYYY-MM-DD>-<change>.md`, from
   the template at the end of the release process document: what changes,
   why, the expected effect, the rollback and the stages.

2. Preflight every new image, flag, flag value and optional package. It also
   leaves the image cached on sparky.

   ```bash
   just inference-preflight <image> --module <pkg> --flag --<flag>=<value>
   ```

3. Take a baseline if there is none or it is stale, on the configuration
   that is running now:

   ```bash
   just inference-bench <profile> baseline-<desc>
   just inference-promote <profile> <result>
   ```

4. Make the stage one commit, with the prior value in its message. An image
   change goes to the fast model first. The same commit carries whatever
   pins the old value, or the gates refuse it:
   - The image or the served name changed: a new model release manifest,
     `release: <name>` on the engine's entry in
     `infrastructure/registry/catalog.yaml`, and the agent registry feed
     rendered again. Run these after editing the Deployment:

     ```bash
     just inference-manifest --engine <main|fast> --name <name>
     just registry-feed render --write
     ```

   - The served name changed: every backend that pins it. The Gotchas of
     `gateway-onboard` say where.

5. Deploy it through `gitops-change`. The main model goes in a window the
   operator has agreed to: each restart is about five minutes without it.

6. Wait for the pod to be Ready and for one real completion, then measure:

   ```bash
   just inference-bench <profile> candidate-<desc>
   just inference-compare <profile> docs/infrastructure/inference/benchmarks/<profile>/<result>.json
   ```

7. Decide.

   | Verdict | Action |
   |---|---|
   | PASS | Keep it and promote the result as the new baseline |
   | WARN | The operator decides. Write the reason in the change record before promoting |
   | FAIL | Revert the stage's commit and confirm the rollback with a real completion |

   Near a threshold, run the candidate again before deciding.

8. Record it: the comparison output and the verdict in the change record,
   committed with the result JSON files.

The gates a stage has to meet, and which model goes first for which kind of
change, are in [references/stage-gates.md](references/stage-gates.md).

## Verify

- The engine answers a real completion through its hostname, and `model` in
  the answer is the served name:

  ```bash
  curl -sk -m 120 https://llm-fast.almckay.io/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"model":"x","messages":[{"role":"user","content":"Say OK"}],"max_tokens":20}' \
    | jq -c '{model, tokens: .usage.completion_tokens}'
  ```

  That is the fast model; `llm.almckay.io` is the main one.
- `just inference-compare` printed PASS, or WARN with the reason recorded.
- The profile's `BASELINE` names the promoted result.
- `just test` passes: it renders the agent registry feed, which fails on an
  engine whose image or name has no manifest.

## Approval points

- Anything that takes an engine or a broker down: a rollout, a restart, a
  scale. Ask before each one, the fast model included.
- The window for the main model.
- Promoting a WARN.
- Reverting a stage.
- Opening and merging each pull request.

## Hand off

- To deploy a stage: `gitops-change`.
- If the engine wedges during a stage: `incident-capture`, then
  `just inference-restart <engine>`.
- For the backends that pin a served name: `gateway-onboard`.
- After the last stage: `cluster-health`.

## Gotchas

- Ready and a 200 from `/health` do not show that the engine serves, or
  serves fast. A wedged engine answers both.
- Load sent straight to an engine Service hangs: the broker sees the engine
  as idle and sleeps it. All load goes through the broker.
- `kubectl rollout restart` on a `vllm` Deployment is reverted by Flux
  during the weight load. Delete the pod, which is what
  `just inference-restart` does.
- On this node (`aarch64`, sm_121) the `-aarch64-cu129` tag of v0.30.0 dies
  on import; `-aarch64` (CUDA 13) starts. Check the CUDA variant of a tag
  before preflighting it.
- A preflight where every flag comes back `NOT FOUND` means the CLI crashed,
  not that the flags are missing. Look at the image, not at other spellings.
- Upstream documenting a flag does not put it in the image. Optional extras
  such as `b12x` are not in the official build.
- The `vllm bench serve` client counts client-side queue time inside TTFT
  and the custom harness does not. Never put the two in one comparison
  series.
- The main-model stall appears only under sustained concurrency. Skipping
  the soak skips the one test that finds it.
- A sleep/wake suite that reports the in-flight count stuck is the broker's
  counter leak. Restart that broker pod, with approval, and run it again.
- A gate that fails in the baseline too is reported as pre-existing (WARN).
  Fix it separately.
- The embeddings engine has no benchmark profile, release manifest, capture
  or restart recipe. A change to it goes through `gitops-change` and is
  checked with one embeddings request.
- A drift run is never promoted. A WARN or FAIL on one means the platform
  changed underneath the deployment.
