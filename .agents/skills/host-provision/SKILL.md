---
name: host-provision
description: Use when changing what Ansible manages on a cluster host - a node's labels, taints, kubelet reservations or eviction thresholds, the host firewall, the registry mirror file, the K3s version, a role or playbook under infrastructure/ansible - or when joining a new node, or when asked whether the hosts still match the inventory. Covers the inventory edit, the checks an agent runs (inventory, lint, reachability, the dry run and how to read it), which recipe applies which change and what it restarts, and the operator's run.
---

# Host provision

Ansible owns what sits under Kubernetes on each host: K3s and its
configuration, node labels and taints, the firewall. A run can restart K3s
on a host, and one of the hosts is the operator's desk. So an agent prepares
the change and proves it with a dry run, and the operator makes every run
that changes a host.

## When to use

- A host variable in `infrastructure/ansible/inventory/hosts.yml` changes: a
  label, a taint, a reservation, an eviction threshold, a flag.
- A role or a playbook under `infrastructure/ansible/` changes.
- The K3s version changes.
- "Do the hosts still match the inventory?": step 3 only, with
  `just provision-check`.
- A node joins the cluster: read
  [references/new-node.md](references/new-node.md) first.

Something else applies when:

- The change is an OS, driver or kernel update, or a reboot:
  `host-maintenance`.
- The change is to something inside the cluster: `gitops-change`.
- The change is to Flux itself, its controllers or its root objects. The
  recipes are listed in `infrastructure/ansible/README.md`; no skill covers
  them.
- A node is NotReady or pods cannot reach each other: `troubleshoot`.

## Before you start

- **The machine.** Ansible runs from rig0 and nowhere else. The inventory
  gives rig0 a local connection, so whichever machine runs a playbook is
  configured as rig0.
- **The collections**, once per checkout. A new worktree has none, and every
  playbook then fails with `couldn't resolve module/action`:

  ```bash
  just ansible-deps
  ```

- **Reachability.** Every host answers:

  ```bash
  just ansible-ping
  ```

- **The hosts.** If the run includes rig0, read
  [references/rig0.md](references/rig0.md). If it includes sparky, a restart
  of K3s there is treated as engine downtime: see Gotchas.

## Steps

1. Edit the inventory or the role. In the inventory, the comment above a
   value says why it is set and what it was before, as the existing ones do.

2. Check the edit:

   ```bash
   just inventory
   just lint
   ```

3. Dry-run the host. It changes nothing on the host and takes about two
   minutes. Keep the output outside the repository.

   ```bash
   just provision-host <host> --check --diff > <file> 2>&1
   awk '/^TASK/{t=$0} /^(changed|fatal):/{print t; print}' <file>
   ```

   For a firewall-only change use `just firewall-apply <host> --check --diff`;
   for every host at once, `just provision-check`.

   Three results appear in every dry run and are not drift:

   | Task | Why it always reports a change |
   |---|---|
   | `Update apt cache` | Refreshing the package lists counts as a change |
   | `Save hardware facts to file` | The device count cannot be read in a dry run and shows as 0 |
   | `Write updated kubeconfig` and the local kubeconfig directory, on asio | The file is written again on every control-plane run |

   Every other line is what the real run will do. It should be the edit and
   nothing else. A line the edit does not explain is a host that has drifted
   from the inventory: stop and tell the operator before going on.

4. Find the recipe, and what it restarts:

   | The change | Recipe | Restarts |
   |---|---|---|
   | Firewall rules | `just firewall-apply <host>` | Nothing |
   | A label or a taint | `just provision-host <host>` | Nothing: they are set through the API |
   | A kubelet value on a worker (reservation, eviction threshold), or the registry mirror file | `just provision-host <host>` | `k3s-agent` on that host, without asking |
   | The K3s configuration on asio, or the registry mirror file there | `just provision-host asio -e k3s_allow_control_plane_restart=true` | `k3s` on asio: the API server and etcd |
   | The K3s version | `just upgrade-k3s` | K3s on every host: asio first, then all the workers at once |

   The dry run settles it for a worker: a `Restart K3s agent after config
   content change` line means the real run restarts the agent.

5. Tell the operator what the dry run shows and what will restart, and
   agree when.

6. Commit the change and take it through `change-preflight` to a pull
   request. The run comes after the merge, from an up-to-date `main`.

7. The operator runs the recipe on rig0.

8. Verify.

## Verify

- A second dry run of the host shows only the three results in step 3.
- The node is Ready and carries what the inventory says:

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get node <host> -o json \
    | jq '{ready: (.status.conditions[] | select(.type=="Ready") | .status), labels: (.metadata.labels | with_entries(select(.key | startswith("topology.kubani.io")))), taints: .spec.taints}'
  ```

- A kubelet value is the one the kubelet runs with:

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get --raw /api/v1/nodes/<host>/proxy/configz \
    | jq '.kubeletconfig | {kubeReserved, systemReserved, evictionHard, evictionSoft}'
  ```

- `just validate-cluster` passes.
- After a firewall change, `just validate-network` passes. It reads the
  host's own routes and firewall, so it runs on that node.
- After a reservation change, `just capacity` shows fresh usage and the
  new allocatable value. Check that `docs/infrastructure/cluster/capacity.md` has the new figure.

## Approval points

Every command that changes a host is the operator's to run:

- `just firewall-apply`, `just provision-host` and `just provision` without
  `--check`.
- `just upgrade-k3s`, and either approval flag: `k3s_allow_upgrade`,
  `k3s_allow_control_plane_restart`.
- Any run that restarts K3s on rig0, on sparky or on asio, and its timing.
- Everything in the new-node reference from the bootstrap on.
- Opening and merging the pull request.

An agent runs the checks, the dry runs and the read-only commands under
Verify.

## Hand off

- For the pull request: `change-preflight`.
- When the run is done: `cluster-health`.
- If a node comes back NotReady, or pod traffic between nodes stops:
  `troubleshoot`.
- If the change also needs a reboot: `host-maintenance`.

## Gotchas

- `infrastructure/ansible/ansible.cfg` is not read. The recipes run from the
  repository root, and the justfile supplies the roles and collections
  paths. Nothing else in that file applies: not the vault password script,
  not the fact cache.
- A worker's agent restarts without asking when its configuration file or
  the registry mirror file changes. Only the control plane has a flag to
  refuse.
- A change to a comment in `infrastructure/ansible/files/registries.yaml` is
  a change to the file, and restarts K3s on every host that receives it.
- Pods keep running through a restart of the agent. The kubelet, kube-proxy
  and Flannel on that host restart with it.
- sparky may be the exception. The kubelet that started there on 2026-12-18
  rejected every engine pod with `UnexpectedAdmissionError`, because the GPU
  was not yet reported healthy. That was a reboot. Whether a restart of the
  agent alone does the same is not known, so ask before any run that
  restarts it there.
- Removing a label or a taint from the inventory does not remove it from
  the node. Remove it there as well, with `kubectl label node <host> <key>-`
  or `kubectl taint node <host> <key>-`, which is the operator's command.
- Setting `kubelet_eviction_hard` replaces the kubelet's whole list. Restate
  the `nodefs` and `imagefs` thresholds with it, as the existing entries do.
- On asio the `reserved_cpu` and `reserved_memory` values in the inventory
  are not applied: the server configuration template has no kubelet
  arguments.
- A version change is refused by an ordinary run. `just upgrade-k3s` is the
  only path, and it restarts every worker in one batch unless
  `worker_serial` is set.
- A run that includes asio writes the cluster's admin kubeconfig to `.kube/`
  in the checkout it runs from. The directory is ignored by git. Do not read
  the file.
- The GPU role does not install a driver: `skip_driver_install` defaults to
  true. Leave it. Its install path was written for another architecture and
  another driver branch.
- The Tailscale recovery drop-in has a playbook of its own,
  `infrastructure/ansible/playbooks/tailscale-recovery.yml`, with no recipe.
  It reloads systemd and restarts nothing.
