# Stage gates

Read this when planning the stages of a serving change: which engine takes
the change first, what the stage has to show, how long it soaks and how it
is undone. "Pod is Ready" is never a gate.

## By kind of change

| Change | First on | Gate | Soak | Rollback |
|---|---|---|---|---|
| Image | The fast model, 48 hours | Fast: PASS, or WARN with a reason. Then main: PASS on `perf`, `soak.no_stalls` at concurrency 4 for 30 minutes, no Xid in the kernel log | 72 hours of real traffic before the next stage | Revert the commit. Preflight the previous image first so it is cached on sparky |
| Scheduler or async flag | Main only | PASS, and ITL p95 at concurrency 4 not more than 10% worse | 48 hours | Revert the flag |
| Speculative decoding | Main only | Decode at concurrency 1 at least 1.4 times the baseline; acceptance above 60% (`vllm:spec_decode_*`); a clean soak; no Xid | 7 days, because the upstream fault depends on load | Revert the flag. On an Xid, test once more with prefix caching off before giving up |
| Batching or token limits | Main only | TTFT p95 on the 8k and 32k scenarios and ITL p95 at concurrency 4 within thresholds. Pick the value that wins on the live traffic mix | 48 hours | Revert the flag |
| Weight loading | Fast, then main | The weight-load time in the engine log. No gate on serving metrics | 24 hours | Revert the flag |
| KV cache size | Main | Prefix hit rate from `/metrics` within 5 points of the baseline over 24 hours | 72 hours | Raise the value |
| Host (OS, driver, kernel) | Fast first after the reboot, then main | Boot to Ready, the driver loads, a completion from each engine, and the drift comparison on main is PASS | 7 days | There is none short of a reimage: the host-maintenance skill has the checks that come before |

## Why the fast model goes first for an image

It shares the image and the sleep mode with the main model, so it is a cheap
test of the pull, the startup and sleep and wake. It runs eagerly and is a
dense model, so it proves nothing about MoE kernels, CUDA graphs or the KV
cache type. A flag that only matters for those goes to the main model
directly.

## What each suite gates

| Suite | Gates |
|---|---|
| `perf` | `perf.no_errors` |
| `sleepwake` | `all_cycles_completed`, `output_sane_after_wake` |
| `soak` | `soak.no_stalls`, `soak.no_errors`. A request silent for 60 seconds is a stall |

## Thresholds

| Verdict | When |
|---|---|
| FAIL | A metric 25% or more worse, or a gate that passed in the baseline now fails |
| WARN | 10% or more worse, a metric gone, or a gate failing in both |

A difference under 2 ms or 2 tokens a second is ignored. Run-to-run noise on
this hardware is a few percent. The numbers live in
`infrastructure/scripts/inference_bench/profiles.json`; changing a profile
invalidates earlier comparisons, so take a new baseline in the same change.

## Which path to measure

Through the broker for a change to the engine. Through the gateway
(`ai.almckay.io`) as well for a change that affects the gateway, compared
with the broker path and not only with its own history.
