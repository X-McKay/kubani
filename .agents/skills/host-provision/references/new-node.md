# Joining a new node

Read this when a host that is not in the cluster is to become a worker.

The join playbook adds workers only. It stops on a second control-plane
host: more than one is not implemented.

Every step that touches the new host is the operator's. An agent prepares
the inventory entry and the files in step 7, and runs the checks.

## Before the first playbook

The operator has the host installed, on the LAN, and reachable by SSH. The
bootstrap accepts Debian and Ubuntu only.

On a GPU host, read the Gotchas of `.agents/skills/host-maintenance/SKILL.md`
first. The bootstrap upgrades every package on the host, and that is how a
driver branch that does not work arrives.

## Steps

1. Add the host to the `workers` group in
   `infrastructure/ansible/inventory/hosts.yml`, with its LAN address as
   `ansible_host` for now. The entry needs:

   | Variable | Why |
   |---|---|
   | `tailscale_ip` | Every playbook asserts it. Filled in at step 4 |
   | `reserved_cpu`, `reserved_memory` | The agent configuration template has no default for them |
   | `topology_labels` with `site`, `network-zone` and `usage-class` | The role refuses a node without all three |
   | `node_labels`, `node_taints`, `gpu`, `block_wifi` | As the host needs. Copy the nearest existing entry |

2. The operator gives Ansible its access. The first asks for a user and a
   port and copies the SSH key to every host; the second prints the commands
   to run on the node for `sudo` without a password:

   ```bash
   just ssh-keys
   just sudo-bootstrap
   ```

3. The operator bootstraps the host. This upgrades all packages, installs
   Tailscale, turns off SSH password sign-in, and enables the firewall with
   incoming traffic denied by default:

   ```bash
   just bootstrap-node <host>
   ```

   It does not reboot. If it reports that a reboot is required, the operator
   reboots before going on.

4. The operator signs the host in to Tailscale on the host itself, then
   reads its address there with `tailscale ip -4`. Put that address in both
   `ansible_host` and `tailscale_ip`.

5. Check the host from rig0:

   ```bash
   just known-hosts-refresh
   just ansible-ping
   just preflight
   ```

6. The operator joins it:

   ```bash
   just add-node <host>
   ```

7. In the same pull request as the inventory entry:
   - the node's name in `EXPECTED` in
     `infrastructure/scripts/check-cluster-identity.sh`. Without it
     `just cluster-identity` fails from then on;
   - a row for it in `docs/infrastructure/cluster/capacity.md`;
   - its entry in "What runs on each node" in
     `docs/infrastructure/operations/node-maintenance.md`.

   Then run `just drift` and `just test`: either may name another file
   that lists the nodes.

## Verify

- The node is Ready with its labels: the first command under Verify in the
  skill.
- `just cluster-identity` and `just validate-cluster` pass.
- `just capacity` lists the node.
- A dry run of the new host shows only the three results the skill lists as
  not drift.

## What can go wrong

- The Tailscale sign-in key, if one is used, is a credential. The operator
  types it on the host. It does not go into the inventory, a command line an
  agent writes, or the conversation.
- After step 3 the host accepts SSH by key only. If the key was not copied
  in step 2, the host has to be reached at its console.
- A node's name in Kubernetes is the host's name in lower case: a host
  called `RIG0` joins as `rig0`.
- Nothing is scheduled on a new node because of its name. Workloads select
  on `topology.kubani.io/` labels, so the labels decide what lands there.
