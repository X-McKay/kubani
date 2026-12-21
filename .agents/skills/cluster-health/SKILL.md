---
name: cluster-health
description: Use to check the state of the running cluster - when asked for cluster status or health, whether a merged change has landed, whether something is down, or to validate the cluster after a change, a reconcile or a host restart. Read-only checks of nodes, Flux, services, DNS, TLS, pods, events, capacity, alerts and the tailnet, ending in a report of what is wrong.
---

# Cluster health

Check the running cluster and report what is wrong. Every step reads; none
changes anything. Fixing what it finds belongs to another skill or runbook.

## When to use

- Asked for the status or health of the cluster.
- After a change has been pushed, to see whether Flux applied it and nothing
  else broke.
- After a reconcile, a host restart or a network event.
- Before a risky change, to know what was already broken.

To check a change before it is pushed, use `change-preflight`. That checks
the repository; this checks the cluster.

## Before you start

- A kubeconfig for the cluster: `KUBECONFIG=/home/al/.kube/config`.
- When checking a change, its commit on `main`. Pull requests are squashed,
  so that is the merge commit and not the branch's.
- Steps 1 to 7 run from any machine with the kubeconfig. Step 8 needs a
  machine on the tailnet.

## Steps

1. `just cluster-identity`. It confirms that `kubectl` points at this
   cluster by its node names. If it fails, stop: every later check would be
   describing some other cluster.
2. `./infrastructure/scripts/validate_cluster.sh --full`. About 50 checks in
   a few seconds: core components, Flux, services by tier, DNS, HTTPS, TCP,
   certificates, nodes. Exit 0 is pass (with or without warnings), 1 is a
   failed check, 2 is an unreachable cluster. Read
   [references/checks.md](references/checks.md) when a line needs
   interpreting, or to choose a narrower mode.
3. `just validate-flux`. The `infrastructure`, `databases` and `apps`
   Kustomizations, their dependencies and health checks. When checking a
   change, also confirm the revision Flux applied is its commit on `main`:

   ```bash
   KUBECONFIG=/home/al/.kube/config flux get kustomizations -A
   ```

4. Pods that are not running:

   ```bash
   KUBECONFIG=/home/al/.kube/config kubectl get pods -A --no-headers | grep -v -E 'Running|Completed'
   ```

5. Warnings, newest last. Read the age column; old events stay listed:

   ```bash
   KUBECONFIG=/home/al/.kube/config kubectl get events -A --field-selector type!=Normal --sort-by=.lastTimestamp | tail -20
   ```

6. `just capacity`. Node memory against the ceilings in
   `docs/infrastructure/cluster/capacity.md`. It exits 1 when a node is over.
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
| Pods | Each pod not running, with its namespace and state |
| Capacity | Any node over its ceiling, with the figures |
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

- A pod listed as `Unknown`, `ContainerStatusUnknown` or
  `UnexpectedAdmissionError` is usually the record of a pod that died with a
  node restart, not an outage. Check the Deployment's ready count before
  calling the service down. The validation counts these records, so it can
  warn `1/3 running` for a Deployment that is fully available.
- `just validate-cluster` takes no flags and runs the standard mode, without
  the certificate and node checks. Run the script itself for `--quick` or
  `--full`.
- `just alerts` reads Alertmanager through the Grafana pod. When Grafana is
  down it fails to connect. Report that as a monitoring failure; it does not
  mean there are no alerts.
- `just validate-network` reads the routes and firewall of the host it runs
  on. It must run on a cluster node and says nothing about the other nodes.
  `just audit` includes it.
- `just live-service-probes` reads service credentials from cluster Secrets
  to sign in to each service. It is read-only, but run it when a real
  end-to-end probe is wanted, not as part of every look.
- A wrong `kubectl` context makes every check pass or fail about a different
  cluster. Step 1 exists for that; do not skip it.
