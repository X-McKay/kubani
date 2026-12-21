# Storage

Read this when a PersistentVolumeClaim is Pending, a pod cannot mount its
volume, a volume is full, or a pod cannot move off a node because of its
volume.

| Class | Backed by | Used for | Tied to one node |
|---|---|---|---|
| `longhorn` | Replicated block storage | PostgreSQL, Qdrant, FalkorDB | No |
| `local-path` | A directory on the node | Caches and rebuildable state, and on sparky the model weights (`model-storage`), which are not rebuildable from inside the cluster | Yes |
| `local-path-retain` | The same, kept after the claim is deleted | The PostgreSQL recovery copy | Yes |
| `nas-smb`, `nas-nfs` | The NAS | Backups and shared data. A models volume is declared and no pod mounts it | No |

## Diagnostics

```bash
KUBECONFIG=/home/al/.kube/config kubectl get pvc -A
KUBECONFIG=/home/al/.kube/config kubectl describe pvc <claim> -n <namespace>
KUBECONFIG=/home/al/.kube/config kubectl get pv | grep <claim>
KUBECONFIG=/home/al/.kube/config kubectl describe pv <volume> | grep -A8 'Node Affinity'
KUBECONFIG=/home/al/.kube/config kubectl get volumes.longhorn.io -n longhorn-system
KUBECONFIG=/home/al/.kube/config kubectl get pods -n longhorn-system -o wide | grep -v Running
KUBECONFIG=/home/al/.kube/config kubectl get pods -n smb-csi-driver
KUBECONFIG=/home/al/.kube/config kubectl get pods -n nfs-csi-driver
```

The Events of the pod that cannot start name the mount error.

## Known causes

| Symptom | Cause | Fix |
|---|---|---|
| Pod Pending, "volume node affinity conflict" | Its volume is `local-path` on one node and the pod is now selected for another | Schedule the pod where the volume is, in git. Moving the data is a recovery procedure, not a restart |
| Claim Pending on `nas-smb` or `nas-nfs` | The share does not exist or the NAS is unreachable; or the CSI driver pods are down | The driver pods above; the share itself is the operator's |
| Longhorn volume `degraded` or `faulted` | A replica's node or disk is unavailable | `kubectl get volumes.longhorn.io`; a node that is down is the nodes reference. Do not delete replicas |
| Pod fails to mount, "permission denied" on the volume | Ownership on the volume does not match the container's user | `docs/infrastructure/operations/registry-storage-recovery.md` is the worked case |
| Volume full | The workload outgrew it | Grow the claim in git where the class allows it; `PvcAlmostFull` is the alert for this |
| vLLM starts and cannot find its weights | The model volume is empty or points at a share that is not there | The inference reference |

## Fix routes

- Claims, classes and placement are fixed in git.
- Deleting a claim or a volume destroys data, except on `local-path-retain`.
  Never do it to clear a Pending state. It is always the operator's
  decision.
- `longhorn-system` is the operator's namespace for writes.
- A PostgreSQL backup check, a restore drill or lost data is
  `.agents/skills/postgres-restore/SKILL.md`.
