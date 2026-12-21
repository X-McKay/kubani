# Manifests for a model behind the gateway

Read this when writing the objects for a new model. Each is the shape of one
that is live for the fast model; copy it and change the names. The first
three go in `infrastructure/gitops/apps/ai-gateway/models.yaml`.

## The backend pair

```yaml
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayBackend
metadata:
  name: <name>
  namespace: ai-gateway
spec:
  ai:
    provider:
      openai:
        model: <served name>
      host: <service>.vllm.svc.cluster.local
      port: 8000
  policies:
    auth:
      secretRef:
        name: backend-cred-<name>
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayBackend
metadata:
  name: <name>-passthrough
  namespace: ai-gateway
spec:
  static:
    host: <service>.vllm.svc.cluster.local
    port: 8000
  policies:
    auth:
      secretRef:
        name: backend-cred-<name>
```

| Field | Value |
|---|---|
| `model` | Exactly the id the engine lists at `/v1/models`. The gateway sends this name whatever the client asked for |
| `host`, `port` | The Service and its Service port. The broker Service when the engine has a broker |
| `policies.auth` | Only when the engine runs with `--api-key`. Leave the block out otherwise, as the embeddings backends do |

## The engine's key

The Secret has one key, `Authorization`, holding the header value the engine
expects. It is encrypted and its namespace is `ai-gateway`. The existing
ones are files in `infrastructure/gitops/apps/ai-gateway/agents/`, listed in
that directory's `kustomization.yaml`; put a new one beside them. The engine reads the
same key from its own Secret in `vllm`, `llm-api-key`. Rotating one means
rotating both and restarting the engine. Whether the gateway picks up a
changed Secret without a restart has not been checked here, so send a real
completion after a rotation.

## The route

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: <name>-v1
  namespace: ai-gateway
spec:
  parentRefs:
    - name: ai
  hostnames:
    - <host>.almckay.io
  rules:
    - matches:
        - path: {type: Exact, value: /v1/models}
        - path: {type: Exact, value: /tokenize}
        - path: {type: Exact, value: /detokenize}
      backendRefs:
        - group: agentgateway.dev
          kind: AgentgatewayBackend
          name: <name>-passthrough
    - matches:
        - path: {type: PathPrefix, value: /v1/completions}
      backendRefs:
        - group: agentgateway.dev
          kind: AgentgatewayBackend
          name: <name>-passthrough
    - matches:
        - path: {type: PathPrefix, value: /v1}
      backendRefs:
        - group: agentgateway.dev
          kind: AgentgatewayBackend
          name: <name>
```

The more specific matches win, so the last rule takes everything else under
`/v1`, chat completions included. The live routes also send `/v1/embeddings`
to `embeddings-passthrough`; keep that rule if clients of the hostname ask
for embeddings.

## The hostname

In `certificates.yaml`:

```yaml
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: <host>-tls
  namespace: ai-gateway
spec:
  secretName: <host>-tls
  issuerRef:
    name: letsencrypt-prod
    kind: ClusterIssuer
  dnsNames:
    - <host>.almckay.io
```

In `ingress-legacy-hosts.yaml`, copy the `llm-fast` Ingress: the same
annotations, the new host, the backend Service `ai` on port 80, and the TLS
secret named above. TLS ends at Traefik; the gateway listens on plain HTTP
inside the cluster.

## The network path

The existing pair lets the gateway's data plane reach pods labelled
`kubani.io/role: gpu-broker` in `vllm` on port 8080, and the embeddings pods
on 8000. For a pod that neither covers, add both sides:

| Side | File | Rule |
|---|---|---|
| Out of the gateway | `netpol-ai-gateway.yaml`, policy `allow-data-plane-to-vllm-egress` | The pod's port, to namespace `vllm` |
| Into `vllm` | `netpol-vllm-from-gateway.yaml` | A policy selecting the engine's pods, from namespace `ai-gateway`, on the pod's port |

## The default group

`ai.almckay.io` serves the backend named `default`, a list of tiers:

```yaml
spec:
  ai:
    groups:
      - providers:
          - name: main
            openai:
              model: <served name>
            host: llm-api.vllm.svc.cluster.local
            port: 8000
      - providers:
          - name: fast
            ...
```

The gateway uses the first tier until its health policy evicts it, then the
next. A provider added to an existing tier shares that tier's load; a new
tier is a further fallback. Each provider carries its own `policies.auth`
when its engine has a key.
