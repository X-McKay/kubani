# Certificates and TLS

Read this when a Certificate is not Ready, a browser or client reports a
certificate error, or Traefik serves its default certificate.

cert-manager issues every public certificate from Let's Encrypt by DNS-01
through Cloudflare. An Ingress with the `cert-manager.io/cluster-issuer`
annotation gets a Certificate created for it, named after its
`tls.secretName`. Internal certificates come from the cluster's own issuers.

## Diagnostics

```bash
KUBECONFIG=/home/al/.kube/config kubectl get certificate -A
KUBECONFIG=/home/al/.kube/config kubectl describe certificate <name> -n <namespace>
KUBECONFIG=/home/al/.kube/config kubectl get certificaterequest,order,challenge -n <namespace>
KUBECONFIG=/home/al/.kube/config kubectl get clusterissuer
KUBECONFIG=/home/al/.kube/config kubectl logs -n cert-manager -l app=cert-manager --tail=50

# What is actually served
openssl s_client -connect <name>.almckay.io:443 -servername <name>.almckay.io </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -dates
```

`./infrastructure/scripts/validate_cluster.sh --full` lists every
Certificate with its state.

## Known causes

| Symptom | Cause | Fix |
|---|---|---|
| Certificate `Ready=False`, a Challenge pending | The DNS-01 record was not created or has not propagated; or the Cloudflare token is wrong | The Challenge's status and the cert-manager log |
| Certificate `Ready=False`, reason `IncorrectCertificate`, "Secret was issued for" another name | Two Certificates claim one Secret: an older hand-written one and the one created from the Ingress annotation | Keep one in git. If the other Certificate no longer exists, the Secret's `cert-manager.io/certificate-name` annotation still points at it; correcting that annotation is a live write and reissues, so ask first |
| Traefik serves `TRAEFIK DEFAULT CERT` | No Ingress or route claims that host name, or its Secret does not exist yet | The Ingress host and `tls.secretName`, in git; then the Certificate |
| The certificate is valid in the cluster and wrong at the client | The client reaches something else: stale DNS, or a route off the tailnet | The network reference |
| Many Certificates failing at once | The issuer is not Ready, or the Let's Encrypt rate limit is reached | `kubectl get clusterissuer`; the cert-manager log |

## Fix routes

- Certificates, Ingress annotations and issuers are fixed in git.
- Do not delete a Certificate or its Secret to force a reissue without
  asking. Each reissue counts against the Let's Encrypt rate limit, and a
  deleted Secret is an outage until the new one arrives.
- Use the `letsencrypt-staging` issuer when testing a new host name, and
  switch to `letsencrypt-prod` once it issues.
