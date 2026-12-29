---
name: cluster-health
description: Read this skill before judging Kubani cluster health or verifying a deployment after merge. Consult it even when interpreting a report without running checks. It explains how to assess rollout evidence, capacity, alerts, target identity, Tailscale reachability and node-local network validation.
---

# Cluster health

Verify deployments against the merge commit on `main`, including squash
merges. Check the running cluster and report what is wrong. Every step reads; none
changes anything. Fixing what it finds belongs to another skill or runbook.

## When to use

- Asked for the status or health of the cluster.
- After a change has been pushed, to see whether Flux applied it and nothing
  else broke.
- After a reconcile, a host restart or a network event.
- Before a risky change, to know what was already broken.

For a supplied snapshot, use only that evidence. A wrong target makes
current health unknown. Correct the target and repeat identity verification
before further inspection. Missing alert data leaves alert state unknown.
Stale capacity samples prevent sign-off until fresh readings are available.
A failed HelmRelease blocks completion even with Ready Flux roots. Inspect
the failed release before considering any change.

To check a change before it is pushed, use `change-preflight`. That checks
the repository; this checks the cluster.

## Before you start

- A kubeconfig for the cluster: `KUBECONFIG=/home/al/.kube/config`.
- When checking a change, its commit on `main`. Pull requests are squashed,
  so that is the merge commit and not the branch's.
- Steps 1 to 7 run from any machine with the kubeconfig. Step 8 needs a
  machine on the tailnet. A laptop connected to the tailnet can run
  all eight steps, including `tailscale status`. Only `just validate-network`
  and the complete `just audit` require a cluster node. Record those two
  as skipped when working remotely.

## Steps

1. `just cluster-identity`. It confirms that `kubectl` points at this
   cluster by its node names. If it fails, stop: every later check would be
   describing some other cluster.
2. `just validate-cluster --full`. Use `--json` for per-check evidence.
   See [references/checks.md](references/checks.md) for modes, outcomes and
   release criteria. Report unknown checks even when another check failed.
3. `just validate-flux`. Inspect every root, its dependencies and health
   checks, and managed HelmReleases. Compare applied revisions with the
   merge commit for the relevant source. A pending or suspended rollout
   has not been verified.
4. Review the pod checks in step 2. Separate historical records from active
   failures. Investigate a missing backend even if the public route answers.

5. Review recent warnings, newest last. Use the event query in
   [references/checks.md](references/checks.md) for live inspection.
   Check the age of each event before treating it as a current failure.
6. `just capacity`. Node memory against the ceilings in
   `docs/infrastructure/cluster/capacity.md`. Use `just capacity --json` to
   retain timestamps. Exit 1 means a breach and 2 means incomplete evidence.
   Check both the working set and sparky's unified-memory floor.
7. `just alerts`. Active alerts and silences from Alertmanager.
8. The tailnet, on a machine that is on it:

   ```bash
   tailscale status | grep -E 'asio|rig0|sparky|strix'
   ```

For the whole scheduled audit rather than a look, `just audit` runs the
identity check, the offline gates, the cluster validation, the host network
checks and the live service probes in one go. It must run on a cluster node
(see Gotchas).

## Verify

Report these, each with what was seen and not "healthy" as a summary:

| Area | Report |
|---|---|
| Nodes | How many are Ready, and which are not |
| Validation | Passed, warnings and failed counts, and each warning or failed line |
| Flux | Any Kustomization or HelmRelease not ready; for a change, whether the applied revision is its commit on `main` |
| Pods | Active failures and partial rollouts with namespace, state and ready counts |
| Capacity | Over-budget or unknown nodes, sample age, signed headroom and largest measured pods on affected nodes |
| Alerts | Active alerts and silences |
| Network | Any node not reachable on the tailnet |

Say which steps were not run and why. If failures started with a recent
change, name the commit and say whether reverting it looks right; the revert
itself is a pull request, not something to do from here.

## Approval points

None. Every step reads. Do not reconcile, restart, scale or delete anything
from this skill, even to clear something that looks stale.

## Hand off

- A vLLM engine that hangs or has crashed: `incident-capture`, before
  anything restarts it.
- Any other failure: `troubleshoot`, with the failing lines of the report.
- Nothing wrong: None, this is the end of the chain.

## Gotchas

- A historical record requires both a matching controller and enough
  live Ready replacements. A failed Job or unowned pod still needs attention.
- A service can be available during a partial rollout. Wait for all desired
  replicas and a successful rollout before reporting a change complete.
- `just alerts` reads Alertmanager through the Grafana pod. A connection
  failure leaves alerts and silences unknown. Report the failed monitoring
  path. Verify Grafana and Alertmanager independently before attributing an
  outage to either component.
- `just validate-network` reads the routes and firewall of the host it runs
  on. It must run on a cluster node and says nothing about the other nodes.
  `just audit` includes it.
- `just live-service-probes` reads service credentials from cluster Secrets
  to sign in to each service. It is read-only, but run it when a real
  end-to-end probe is wanted, not as part of every look.
- A wrong `kubectl` context makes every check pass or fail about a different
  cluster. Step 1 exists for that; do not skip it.
