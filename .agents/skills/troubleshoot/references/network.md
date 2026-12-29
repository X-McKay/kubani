# Network

Read this when a service is unreachable, DNS is failing, or traffic between
pods is dropped.

Traffic reaches a service by this path, and each hop can be checked: public
DNS name → Traefik's address on the tailnet → an Ingress or IngressRouteTCP
→ the Service → a NetworkPolicy that admits it → the pod.

## Diagnostics

Work from the outside in.

```bash
# 1. The name resolves to a Traefik address, and the port answers
nslookup <name>.almckay.io
curl -sS -o /dev/null -w '%{http_code}\n' https://<name>.almckay.io

# 2. Traefik is up and has its address
KUBECONFIG=/home/al/.kube/config kubectl get svc -n kube-system traefik
KUBECONFIG=/home/al/.kube/config kubectl logs -n kube-system -l app.kubernetes.io/name=traefik --tail=30

# 3. The route and the Service have something behind them
KUBECONFIG=/home/al/.kube/config kubectl get ingress,ingressroutetcp -A | grep <name>
KUBECONFIG=/home/al/.kube/config kubectl get endpointslices -n <namespace> -l kubernetes.io/service-name=<service> -o yaml

# 4. A policy admits the traffic
KUBECONFIG=/home/al/.kube/config kubectl get networkpolicy -n <namespace>

# 5. Cluster DNS
KUBECONFIG=/home/al/.kube/config kubectl get pods -n kube-system -l k8s-app=kube-dns
KUBECONFIG=/home/al/.kube/config kubectl logs -n kube-system -l k8s-app=kube-dns --tail=30
```

`just validate-cluster` checks the routes in the inventory and requires ready,
non-terminating backends. A redirect alone only verifies the public route. `just validate-network`, on a node, checks that node's pod
routes and firewall forwarding.

## Known causes

| Symptom | Cause | Fix |
|---|---|---|
| A new service or a new caller times out; everything else works | No NetworkPolicy admits the path. Every operational namespace denies ingress by default | An allow rule for that path, in git |
| No ready EndpointSlice backend | The Service selector matches no ready pod | The pods reference; or the selector, in git |
| The name does not resolve, or resolves to an old address | The record is missing or stale. ExternalDNS creates records from Ingresses | `KUBECONFIG=/home/al/.kube/config kubectl logs -n external-dns -l app.kubernetes.io/name=external-dns --tail=30`; `docs/infrastructure/configuration/dns.md` |
| Pods on one node cannot resolve or reach other nodes' pods | Flannel routes lost on that node | The nodes reference |
| DNS timeouts across the cluster, Flux cannot resolve `github.com`, image pulls fail on DNS | CoreDNS cannot reach its upstream, or routes are lost | CoreDNS logs for the upstream error; then the nodes reference |
| The same, with `DNSConfigForming` warning events on pods | A node's `/etc/resolv.conf` lists more than three nameservers. The kubelet keeps the first three, and if those are unreachable (for example IPv6 resolvers from router advertisements) CoreDNS loses its upstream | `KUBECONFIG=/home/al/.kube/config kubectl get events -A --field-selector reason=DNSConfigForming` shows the three that were kept. The fix is on the node (operator): three or fewer reachable nameservers |
| `[UFW BLOCK] IN=cni0 OUT=flannel.1` in the kernel log | Benign. Not a cause of anything | `docs/troubleshooting/ufw-block-logs-for-pod-traffic.md` |
| The same lines, and `just validate-network` warns that `FLANNEL-FWD` is missing | Real drops: the chain that accepts pod traffic is gone | Operator; that document, "When the logs would mean something real" |
| HTTP 502 or the default certificate from Traefik | The route exists but its backend or its certificate does not | Endpoints above; the TLS reference |

## Fix routes

- Policies, Ingresses and Services are fixed in git.
- CoreDNS and Traefik run in `kube-system`. Deleting their pods is a write
  there; ask first.
- Do not change firewall policy on the evidence of log lines or iptables
  packet counters. The counters reset whenever the chain is rebuilt.
- Everything under `*.almckay.io` is reachable only on the tailnet. A client
  off the tailnet failing to connect is the design.
