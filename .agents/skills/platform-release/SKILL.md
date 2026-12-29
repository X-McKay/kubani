---
name: platform-release
description: Use when upgrading or reconfiguring a platform component that everything else depends on for traffic or data - Authentik, PostgreSQL, Longhorn, agentgateway, Traefik's configuration, cert-manager, Kyverno - including a Renovate pull request that bumps one of them. Covers the change record, reading the upstream notes for every version crossed, the baseline, one stage per pull request with its way back named first, the gate, the three resource readings and the decision to keep or revert. Not for vLLM or the GPU broker, and not for a host's OS, driver or K3s version.
---

# Platform release

A change to one of these components can take every service down, or damage
data, in a way that a Ready pod does not show. So it is released like an
inference change: know the numbers before, change one thing, read the same
numbers after, and know the way back before starting.

The rings, the rules every stage follows and the change-record template are
in `docs/infrastructure/operations/release-process.md`.

## When to use

- The chart or image version of a platform component changes.
- Its configuration changes in a way that alters how it serves or stores:
  Traefik entry points or middleware, a Longhorn replica count or storage
  class default, PostgreSQL settings or extensions, the gateway's listeners
  or policies.
- Renovate opens a pull request for one of them.

Something else applies when:

- The component is vLLM or the GPU broker: `inference-release`.
- The change is a host's OS, driver or kernel: `host-maintenance`. The K3s
  version, and Traefik's version, which ships inside K3s: `host-provision`.
- The change is a model route or backend on the gateway: `gateway-onboard`.
  An Authentik application or blueprint: `authentik-app`.
- The change cannot alter serving or durability (a limit, a label, a probe
  timing), or the component is one only its own users would miss:
  `gitops-change`.

## Before you start

- **The component's entry** in
  [references/components.md](references/components.md): how it is pinned,
  whether it can go back, and what to check on it.
- **The upstream notes** for every version between the running one and the
  target, not only the target's. Breaking changes and required intermediate
  versions go into the change record.
- **Capacity.** `just capacity` must exit 0. Stop on a breach or incomplete
  evidence. Verify sparky's independent floor on the host if unknown.
- **Backups**, when the component holds data or migrates a schema: steps 1
  and 2 of `postgres-restore`, and a drill if the last one is more than a
  quarter old.
- **Flux.** `just validate-flux` passes before anything changes.

## Steps

1. Write the change record,
   `docs/infrastructure/operations/releases/<YYYY-MM-DD>-<change>.md`, from
   the template at the end of the release process document: before and
   after, why, the risks, the stages, and whether the capacity ledger
   changes.

2. Take the baseline, before any edit, and put the results in the record:

   ```bash
   just live-service-probes
   just capacity
   ```

   Add the component's own check from the reference. A probe that fails now
   is written down as failing before the change.

3. Edit the manifest for the first stage only, and check it without touching
   the cluster:

   ```bash
   just validate-gitops-build
   ```

   Then follow `gitops-change` from its preview step. Read the whole diff: a
   chart upgrade changes rendered objects that the version line does not
   mention.

4. Name the way back in the record before the stage is applied. For most
   stages it is a revert of the stage's commit. Where the reference says the
   component cannot go back, it is a restore, and the operator agrees to
   that before the merge.

5. Agree the window with the operator when the reference says the stage
   interrupts something.

6. Deploy the stage: one commit with the prior value in its message, through
   `gitops-change` to a pull request. Write the merge commit into the record
   as soon as it exists.

7. Gate it once Flux has applied it. All three hold:
   - The release is at the new version:

     ```bash
     KUBECONFIG=/home/al/.kube/config kubectl get helmrelease <name> -n <namespace>
     ```

   - The component's own check passes.
   - `just live-service-probes` gives the baseline's results or better.

8. Take the resource readings at 15 minutes, 2 hours and 24 hours, against
   the table under "Reading cadence" in
   `docs/infrastructure/cluster/capacity.md`, and write each into the
   record. A reading nobody took is written as not taken.

9. Decide, and finish the record: kept or reverted, and why. If the stage
   added or resized a workload, correct its line in the capacity ledger from
   the 24-hour reading.

A further stage starts again at step 3.

## Verify

- The HelmRelease is Ready at the target version and its pods run the
  target image.
- The gate in step 7 held, and still holds at the 24-hour reading.
- The change record has the merge commit, the three readings and the
  decision.
- `just drift` reports nothing new.

## Approval points

- The window.
- Opening and merging each pull request, a revert included.
- Going ahead with a stage whose way back is a restore.
- Everything after a failed migration. Stop there: the next step is the
  operator's.

## Hand off

- To deploy a stage or its revert: `gitops-change`.
- For the backup check and the drill: `postgres-restore`.
- When the last stage is kept: `cluster-health`.
- If the component fails in a way the notes did not predict:
  `troubleshoot`.

## Gotchas

- Reverting the commit is not a way back once a migration has run. The old
  version then starts against a schema it does not know.
- A Renovate pull request is a proposal for a stage. It skips nothing: the
  record, the baseline and the readings still apply, and it may not carry
  every field that has to move together.
- Two platform components are not upgraded on the same day. If something
  degrades, there has to be one change to suspect.
- A stage is not kept because its pod is Ready. A component can be Ready
  and refuse every request.
- The readings at 2 and 24 hours outlive most sessions. Tell the operator
  when each is due rather than closing the record without them.
- `just live-service-probes` counts any pod that is not healthy anywhere in
  the cluster, a leftover failed pod record included. That is why the
  baseline is taken first.
- Stop the line on a failed gate, an alert nobody expected, or a node over
  its ceiling. Revert first and diagnose afterwards, unless the reference
  says the component cannot go back.
- Never `kubectl rollout restart` a component Flux manages, and never edit
  a live object. Flux undoes both within ten minutes.
