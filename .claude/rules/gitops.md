---
paths:
  - infrastructure/gitops/**/*
---

# GitOps Deployment Rules

When working with Kubernetes manifests in `infrastructure/gitops/`:

## Deployment Changes

- Cluster state changes by changing git. Flux applies what is merged to
  `main` and reverts what is not.
- Follow `.agents/skills/gitops-change/SKILL.md` for any change under
  `infrastructure/gitops/`: it holds the steps, the manifest standards and
  the image tag rules. A new service or namespace starts with
  `.agents/skills/new-service/SKILL.md`.
- Never `kubectl apply`, `edit` or `patch` an object Flux manages to make a
  change stick.

## Active Cluster Namespaces

Cluster-services namespaces managed from this repo:

- `flux-system` — GitOps controllers
- `cert-manager` — TLS cert issuance
- `external-dns` — DNS automation
- `gpu-operator` — NVIDIA driver/runtime
- `longhorn-system`, `nfs-csi-driver`, `smb-csi-driver`, `nas-storage` — storage
- `database` — postgresql, falkordb, qdrant
- `cache` — redis
- `monitoring` — prometheus, grafana, alertmanager
- `auth` — authentik
- `ai-gateway` — agentgateway (Phase 2): model routing, API-key budgets,
  MCP backends in Phase 4. See `.claude/rules/auth.md` and
  `.agents/skills/gateway-onboard/SKILL.md`.
- `temporal` — workflow orchestration
- `vllm` — LLM inference
- `registry` — cluster Docker image registry
- `reloader`, `descheduler` — operators
- `tetragon` — eBPF observability trial on strix (observe only; plan
  `docs/plans/ideas/2026-10-17-mcp-gateway-openshell-tetragon.md`)
- `agent-sandbox-system` — agent-sandbox controller and `Sandbox` CRD,
  prerequisite for OpenShell (same plan, section 3)
