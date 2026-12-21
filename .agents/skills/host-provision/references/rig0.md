# rig0

Read this when an Ansible run includes rig0.

rig0 is a worker node and the operator's desk at once. It is also the
machine the playbooks run from.

## How Ansible reaches it

The inventory sets `ansible_connection: local` for rig0. Ansible does not
open an SSH session to it: it runs rig0's tasks on the machine the playbook
was started from. Two things follow.

- A playbook started anywhere else configures that machine as rig0. Run
  from rig0 only.
- `become` is local `sudo`, which has to work without a password for the
  user running the playbook.

## What a run can interrupt

| What the run does | Effect on the desk |
|---|---|
| Restarts `k3s-agent` | The kubelet, kube-proxy and Flannel on rig0 restart. Pods keep running. The desktop session is not touched |
| Changes `system_reserved_memory` or an eviction threshold | Restarts `k3s-agent`, and changes how much memory all pods on rig0 may use together |
| Changes `workstation_memory_policy` | Changes the swapfile and the two out-of-memory daemons on the host |
| Changes `agent_sandbox_node` | Restarts `k3s-agent`, and the node gains or keeps its sandbox label |

rig0 carries platform workloads, so the list of what a restart touches is
long. Read it before agreeing a time:

```bash
KUBECONFIG=/home/al/.kube/config kubectl get pods -A --field-selector spec.nodeName=rig0 --no-headers \
  | awk '{print $1}' | sort | uniq -c
```

## What is deliberately different

- `block_wifi` is not set. rig0 keeps WiFi as its failover when the wired
  link drops; the other three hosts block it.
- The memory policy puts the desktop first: pods give way before anything
  kills a desktop application. The reasoning is in the comments above
  rig0's entry in `infrastructure/ansible/inventory/hosts.yml`.

## Checks on the host itself

rig0 is the local machine, so its files can be read without SSH:

```bash
systemctl show k3s-agent -p ActiveEnterTimestamp
sudo -n true && echo "sudo: no password asked"
```

Do not use `kubectl debug node/rig0` for inspection. A local shell is
faster and leaves no pod behind.
