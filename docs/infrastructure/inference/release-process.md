# Inference Release and Change Process

This is the inference profile of the
[platform release process](../operations/release-process.md). It shares that
process's shape (change record, preflight, baseline, ring 1 canary, gate,
soak, decision, rollback) and its mandatory change-record fields (rollback
commit SHA before the stage is applied, the capacity ledger check, and the
T+15 min / T+2 h / T+24 h resource readings). What follows is what is
specific to vLLM and the gpu-broker: the tooling, the gates, and the image
tag guidance this hardware needs.

Every change to how a model is served goes through this process: a new model, a
new vLLM image, or a changed vLLM flag or `model-config` value. The goal is to
know the expected serving performance before a change, to prove the change did
not make it worse, and to be able to detect later degradation against a known
reference.

It measures the **deployment**, not the model's answer quality: time to first
token, inter-token latency, decode and aggregate throughput, sleep/wake
latency, and stability under sustained load.

Claude runs this through the `inference-release` skill
(`.agents/skills/inference-release/SKILL.md`).

## Tooling

| Command | What it does |
|---|---|
| `just inference-preflight <image> [--module m] [--flag --x=y]` | Pre-pulls the image on the inference node. Reports vLLM, torch and FlashInfer versions. Fails if a required Python module or serve flag/choice is missing from that build. |
| `just inference-bench <profile> <label> [bench args]` | Runs the benchmark as an in-cluster Job next to the engine and writes `benchmarks/<profile>/<UTC>_<label>.json`. Exits non-zero if a gate fails. |
| `just inference-compare <profile> <result.json>` | Diffs a result against the profile's promoted baseline. Verdict is PASS, WARN or FAIL (exit 1 on FAIL). |
| `just inference-promote <profile> <result.json>` | Makes a result the profile's baseline. |

The scripts live in `infrastructure/scripts/inference_bench/`. Profiles (`main`,
`fast`) and regression thresholds are in `profiles.json`. Changing a profile
invalidates comparisons, so re-baseline in the same PR.

### Benchmark client

`vllm bench serve --save-result`, run from the engine image as the
in-cluster Job, is the perf client for v0.30+ (`compare.py` is unchanged —
it reads the same result shape regardless of which client produced it).
Keep its results in their own series, separate from the custom harness's
`sleepwake` and `soak` suites below: those two stay in the custom harness
(they need broker admin-API control and stall detection that `vllm bench
serve` does not do), so a profile's history is the perf-client series plus
the harness series side by side, never merged into one. AIPerf is a third,
separate series again — use it only for NVIDIA-comparable reports, never
mixed into either of the above.

### What a run measures

All load goes through the gpu-broker, the same path clients use. Direct engine
load is unsafe: the broker sees the engine as idle, sleeps it, and requests to
a sleeping engine hang. Once agentgateway fronts an engine (Phase 2), that
engine gets a benchmark profile **per path**: through the broker directly
(what this section always measured) and through the gateway (what clients
actually experience once cutover happens) — run and record both, and compare
the gateway path against the broker path, not just against its own history.

The in-cluster Job receives its profile's engine key from the `llm-api-key`
Secret as `VLLM_API_KEY`; `bench.py` sends it only on completion requests.
The separate `GPU_BROKER_ADMIN_TOKEN` remains exclusive to broker admin calls.
For a workstation run through a broker port-forward, supply `VLLM_API_KEY`
from the encrypted source in the process environment. Do not put credentials
in command arguments or benchmark output. Gateway-only runs can omit the
engine key because the gateway supplies its own backend credential.

| Suite | Measures | Gates |
|---|---|---|
| `perf` | Per scenario: TTFT p50/p95, ITL p50/p95, e2e p50/p95, per-request decode tok/s, aggregate output tok/s. Scenarios cover short prompts, 8k/32k prefill, prefix-cache hits, and concurrency up to `--max-num-seqs`. Output length is pinned with `ignore_eos`, and prompt lengths are calibrated against the live tokenizer. | `perf.no_errors` |
| `sleepwake` | Level-1 sleep through the broker admin API, then transparent wake on a request. Records sleep time and wake-to-first-token time over 3 cycles. | `all_cycles_completed`, `output_sane_after_wake` (catches weights not being restored on wake) |
| `soak` | Sustained load at max concurrency for `--soak-seconds` (default 900). A request that goes silent for 60 s is a stall, which is the GB10 EngineCore wedge. | `soak.no_stalls`, `soak.no_errors` |

The result records the image, the vLLM serve flags, `model-config`, the engine
pod and node, the repo commit and the Flux revision. A number is never separated
from the configuration that produced it.

### Verdicts

`compare.py` checks each metric in its "worse" direction: `*_ms` getting higher,
`*_tps` getting lower. Defaults in `profiles.json`:

- **FAIL**: 25% or more worse, or a gate that passed in the baseline now fails.
- **WARN**: 10% or more worse, a metric has disappeared, or a gate fails in both
  baseline and candidate (a pre-existing defect).
- A change must also exceed `min_abs` (2 ms or 2 tok/s) to count, so jitter on
  very fast paths is ignored.

Run-to-run noise on this hardware is a few percent. If a WARN sits close to the
threshold, re-run the candidate before deciding.

## The process

The steps, in order, are the skill
`.agents/skills/inference-release/SKILL.md`: change record, preflight,
baseline, one stage through GitOps, measure, decide, record. Its reference
has the gate, the soak and the rollback for each kind of change. What
follows is the reasoning the steps rest on.

**One variable per stage.** An image bump and a kernel-backend change go in
separately, each measured against the previous stage's result. Otherwise a
regression cannot be attributed to either one.

**The preflight is what shows a flag exists.** Upstream documentation says
what a flag does; only the preflight shows whether this build of the image
includes it. It must fail on a crash of the CLI itself: `image_preflight.sh`
once reported every flag "NOT FOUND" when `vllm serve --help` crashed on an
import error, which reads like a healthy image that lacks the flags. The
preflight also leaves the image cached on the node, so neither the rollout
nor a rollback waits on a pull of several gigabytes.

**The CUDA variant of a tag matters on this node.** It is a GB10: `aarch64`,
sm_121. `v0.30.0-aarch64-cu129` fails on import (`torch 2.14.0+cu130` with
`torchvision 0.28.0+cu129` raises `torchvision::nms does not exist`), while
`v0.30.0-aarch64` (CUDA 13) starts and enables FlashInfer GDN prefill.

**The fast model is the canary for an image, and for nothing else.** It
shares the image and the sleep mode with the main model. It runs
`--enforce-eager` and is dense, so it proves nothing about MoE kernels, CUDA
graphs or FP8 KV.

**The main model changes in a window.** Its Deployment uses `Recreate`, and a
restart is about five minutes of weight load and kernel compile.

**A drift run is the same benchmark with no change behind it.** Run it after
any change that touches the inference node (driver, K3s, GPU operator,
kernel), when users report slowness, and monthly otherwise as
`just inference-bench main drift-YYYYMM`. It is never promoted. A host change
also calls for `just drift`, which finds the stale fact in the capacity
ledger or a troubleshooting page that a benchmark cannot.

## The model release manifest

The agent registry knows each model release by a reviewed manifest,
`infrastructure/registry/models/<engine>/<name>.yaml`. It is written in the
change that moves the engine, after the Deployment is edited, because the
feed does not render otherwise. As its evidence it names the profile's
baseline at that moment, unless `--benchmark` names another result:

```bash
just inference-manifest --engine <main|fast> --name <name>
```

It reads the engine's image, served name and stated serving arguments from the
committed manifests and prints the path and the next steps. Review the file
(every `null` is a value the repository does not state), then, in the change
that moves the engine, set `release: <name>` on the engine's entry in
`infrastructure/registry/catalog.yaml`. For an engine behind an alias, run
`just agent alias plan` first. A manifest is never edited after it is merged.

A change to an engine's image or served name does not render without a new
manifest: `registry_feed.py render` fails naming the engine. See
`infrastructure/registry/models/README.md`.

## Change record template

```markdown
# <YYYY-MM-DD> <change title>

**Status:** planned | in progress | released | rolled back
**Profiles affected:** main | fast
**Window:** <when main-model restarts happen>

## Change
| | Before | After |
|---|---|---|
| Image | | |
| Flags | | |
| Config | | |

## Why
<problem this solves, evidence, upstream refs>

## Risks and rollback
<known issues; rollback = revert commit <sha>, prior image cached on node: yes/no>

## Stages
1. Preflight: `<command>` → <result>
2. <profile>: <change> → verdict <PASS/WARN/FAIL>, result `<file>`
...

## Results
<compare output per stage>

## Decision
<kept / reverted, and why; baselines promoted>
```
