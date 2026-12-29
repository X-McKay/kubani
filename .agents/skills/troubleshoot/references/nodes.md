# Nodes

Read this when a node is NotReady, unreachable, under memory pressure, or
has restarted.

The cluster is four nodes on one LAN, with K3s bound to Tailscale: asio is
the control plane, sparky the GPU node, rig0 and strix workers. rig0 is also
the operator's workstation.

## Diagnostics

```bash
KUBECONFIG=/home/al/.kube/config kubectl get nodes -o wide
KUBECONFIG=/home/al/.kube/config kubectl describe node <node> | tail -50
KUBECONFIG=/home/al/.kube/config kubectl top nodes
tailscale status | grep <node>
```

`just capacity` shows working-set headroom, host available memory and
MemoryPressure separately. Exit 2 means the policy or measurements are
incomplete. Check node membership and sample ages before diagnosing load.
Namespace requests describe scheduling, not measured usage.

On the node itself, when it can be reached:

```bash
journalctl -u k3s-agent --since "30 min ago" | tail -50   # k3s on asio
ip route | grep 10.42
```

`just validate-network`, run on that node, checks its Tailscale interface,
pod routes, CoreDNS reachability and firewall forwarding.

## Known causes

| Symptom | Cause | Fix |
|---|---|---|
| Node Ready but its pods cannot reach pods on other nodes; DNS failures in pod logs | Flannel routes lost after Tailscale restarted or was upgraded. `ip route` on the node shows no `10.42.x.0/24` routes to the others | Restart K3s on that node (operator). A systemd drop-in now does this when Tailscale restarts; see `docs/troubleshooting/flannel-routes-lost-after-tailscale-upgrade.md` |
| Node NotReady, `tailscale status` shows it offline | The node is off the tailnet, so the API server cannot reach its kubelet | Tailscale on that node (operator) |
| Node over its ceiling in `just capacity` | More was scheduled there than the ledger allows, or a workload grew | Read measured pods and the unattributed gap. Check host processes before adjusting placement or limits in git and updating `docs/infrastructure/cluster/capacity.md` |
| Dead pod records on a node after it came back | Pods that died with the restart, some refused at admission because the GPU plugin was not ready yet | See the pods reference |

## Fix routes

- Restarting K3s or Tailscale, and rebooting, are the operator's. Restarting
  K3s on rig0 disrupts the operator's own session.
- `just firewall-apply <host>` applies only the firewall tasks and never
  restarts K3s. It is still a change to a host; ask first.
- A planned update of a node is not this skill. For sparky it is the
  host-maintenance skill; for the others,
  `docs/infrastructure/operations/node-maintenance.md`.
