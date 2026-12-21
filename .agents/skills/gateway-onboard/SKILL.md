---
name: gateway-onboard
description: Use when putting a model behind the AI gateway (infrastructure/gitops/apps/ai-gateway/) - a backend and route for a new vLLM engine, a hostname for it, a change to the name a backend pins, the default failover group, a timeout or retry - or when pointing a client at ai.almckay.io or one of the llm hostnames. Also says where API keys for clients stand today. Covers the backend pair, the route, the certificate and Ingress, the network path to the engine, the engine's own key, and a real completion as the check.
---

# Gateway onboard

Every model hostname is a route on the `ai` Gateway. The hostname picks the
backend, the backend pins the model name, and the gateway presents the
engine's key, so a client sends neither. Putting a model behind the gateway
is a backend, a route, a hostname and a network path.

## When to use

- A new engine in `vllm` has to be reachable through the gateway.
- The served name of a model changes, so the name its backend pins changes.
- The `default` failover group, a timeout or a retry changes.
- A client is being pointed at the gateway.

Something else applies when:

- The change is how the engine itself is served (image, flags, weights):
  `inference-release`. That skill ends here when the served name changes.
- A browser needs sign-in in front of a service: `authentik-app`.
- A client needs its own API key. The model hostnames do not check keys
  today; see Gotchas. Turning that on changes every client at once, so it
  starts as a plan in `docs/plans/ideas/` and the operator's decision.
- It is an MCP backend on `mcp.almckay.io`, or an agent's backend, policy
  or identity under the gateway's `agents/` directory. Those belong to the
  agent platform and no skill covers them. The engine key Secrets of step 2
  sit in that directory too, and are part of this skill.

## Before you start

- **The engine is serving.** Its Service in `vllm`, the Service port, the
  port the pod listens on, and the exact name it serves:

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get svc,pods -n vllm -o wide
  curl -sk https://llm-fast.almckay.io/v1/models | jq -r '.data[].id'
  ```

  Point a backend at the broker Service (`llm-api`, `fast-model-api`) when
  the engine has one, never at the engine Service: the broker's sleep and
  wake stay underneath the gateway.
- **Whether the engine runs with `--api-key`.** If it does, the gateway needs
  that key too.
- **What the gateway holds now:**

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get gateway,httproute,agentgatewaybackend,agentgatewaypolicy -n ai-gateway
  ```

- **Its own hostname, or a place in the `default` group** that
  `ai.almckay.io` serves, or both.

## Steps

1. Add the backend pair and the route to
   `infrastructure/gitops/apps/ai-gateway/models.yaml`. The manifests to
   copy are in [references/model-backend.md](references/model-backend.md).
   - An `ai` backend that pins the served name, for chat completions.
   - A `static` passthrough backend, for the endpoints the `ai` backend does
     not implement.
   - An HTTPRoute for the hostname that sends each path to one of the two.

2. If the engine has a key: an encrypted Secret `backend-cred-<name>` in
   the `ai-gateway` namespace, holding the same key the engine checks, and a
   `policies.auth.secretRef` on both backends. `sops-secret` has the steps,
   under "The same value in a second file".

3. For a new hostname: a Certificate in `certificates.yaml` and an Ingress in
   `ingress-legacy-hosts.yaml`, both in the gateway's directory. The Ingress
   points at the Service `ai`, port 80. Copy an existing pair as it is: here
   the Certificate has the same name as its Secret, so it and the Ingress
   annotation describe one object. Everywhere else the annotation alone is
   the rule.

4. Check the network path. The gateway may already reach the engine:
   - A broker pod labelled `kubani.io/role: gpu-broker` listening on 8080 is
     covered by the existing pair.
   - Anything else needs an egress rule in `netpol-ai-gateway.yaml` and an
     ingress rule in `netpol-vllm-from-gateway.yaml`, on the port the pod
     listens on.

5. To put the model in the `default` group, add a provider to a tier of the
   `default` backend. Tiers are tried in order; providers inside a tier
   share the load.

6. A timeout or a retry is an `AgentgatewayPolicy` that targets a route.
   `default-timeout-retry` targets only `ai-v1`; add the new route to its
   `targetRefs` if the model needs the same 300 seconds.

7. For a new hostname, add its row to the auth inventory in
   `docs/infrastructure/configuration/authentik-app-access.md` and to the
   table of external services in `AGENTS.md`.

8. Follow `gitops-change` from its preview step. The owning Flux
   Kustomization is `apps`. The preview shows each new backend and route as
   `created`, and the cluster has checked them against the CRDs.

## Verify

After Flux has applied it:

```bash
KUBECONFIG=/home/al/.kube/config kubectl get agentgatewaybackend,httproute,certificate -n ai-gateway
```

- Each new backend is `Accepted`, the route is `Accepted` with its
  references resolved, and the certificate is Ready.
- The hostname lists the served name, and a real completion comes back:

  ```bash
  curl -sk https://<host>/v1/models | jq -r '.data[].id'
  curl -sk -m 120 https://<host>/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"model":"<served name>","messages":[{"role":"user","content":"Say OK"}],"max_tokens":20}' \
    | jq -c '{model, finish: .choices[0].finish_reason, tokens: .usage.completion_tokens}'
  ```

  `model` is the served name and `tokens` is above zero. A 200 from
  `/v1/models` alone proves only the passthrough.
- For a change to the `default` group: the same completion through
  `https://ai.almckay.io`.
- `just drift` reports nothing for the hostname.

## Approval points

- A new hostname. ExternalDNS publishes the record in public DNS.
- A change to the `default` group, or to a timeout, retry or health policy.
  Every client of `ai.almckay.io` gets it at once.
- A change to the name an existing backend pins.
- A rule added to the `vllm` namespace's policies.
- Any policy that makes a model hostname check a key or a token.
- Opening and merging the pull request.

## Hand off

- For the engine's key: `sops-secret`.
- With the manifests ready: `gitops-change`, from its preview step.
- After the merge: `cluster-health`. If a request fails: `troubleshoot`.
- To measure the model through the gateway: `inference-release`.

## Gotchas

- The model hostnames accept a request with no key, and with any key. The
  tailnet is the only gate. `just gateway-key <name>` writes an encrypted
  Secret that no policy reads, and no key has been issued.
- The `model` field of a chat completion does not route it. The hostname
  picks the backend and the backend replaces the name. The embeddings
  hostname passes requests through unchanged, so there the served name is
  required and a wrong one answers 404.
- A backend that pins a name the engine does not serve fails every request.
  The name is also pinned in the `agents/` backends, in
  `infrastructure/gitops/apps/vllm/` and in the agent registry feed. Find
  every place with `git grep -n '<served name>' -- infrastructure/gitops`
  and change them in one change.
- NetworkPolicy matches the port the pod listens on, not the Service port.
  The brokers are Service port 8000 and pod port 8080: backends say 8000,
  policies say 8080.
- A `traffic` policy attaches to a Gateway or a route, not to a backend. The
  preview rejected a backend target when it was tried.
- Without a health policy a failover group never evicts a tier, so it never
  fails over. `default-failover-health` treats 429 as unhealthy because the
  broker answers 429 while it wakes an engine.
- The `ai` backend does not implement `/v1/models`, `/tokenize` or the legacy
  `/v1/completions`. `/v1/models` answered 400 through it, which is why the
  passthrough backend exists.
- A new route has no timeout or retry policy until one targets it.
