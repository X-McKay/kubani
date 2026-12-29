# AGENTS.md

Instructions for coding agents (Claude Code, Codex and others) working on the
Kubani infrastructure repository. This is the only instruction file: Claude
Code reads it because the repository has no `CLAUDE.md`, so do not add a
`CLAUDE.md` or `CLAUDE.local.md` beside it.

This repo owns provisioning, GitOps, and operations for the homelab cluster. Runtime code, MCP server implementations, and UI code live in separate workstreams — see [docs/infrastructure/repository-scope.md](docs/infrastructure/repository-scope.md).

---

## Working Principles

### Think Before Coding
State assumptions explicitly. Surface tradeoffs. If uncertain, ask.

### Surgical Changes
Touch only what you must. Don't improve adjacent code. Match existing style. Remove only orphans your changes created.

### Goal-Driven Execution
Transform tasks into verifiable goals. State a brief plan with verification steps. Loop until verified.

### GitOps First
Cluster state is defined in `infrastructure/gitops/` and reconciled by Flux. Prefer committed manifests over imperative `kubectl apply`. Use `kubectl` for inspection, debugging, and time-sensitive recovery.

---

## Repository Layout

```
infrastructure/
├── ansible/          # Host bootstrap and K3s provisioning
├── gitops/           # Flux-managed Kubernetes manifests
├── mcp/              # MCP backend registry
├── registry/         # Model release manifests and the registry feed
└── scripts/          # Infrastructure helpers and validation
docs/
├── infrastructure/   # Cluster, configuration, gitops, operations runbooks
├── troubleshooting/  # Incident playbooks and known issues
└── plans/            # In-flight and archived planning docs
tests/                # pytest suite for the scripts, manifests and skills
.agents/skills/       # Procedures, one skill per task (every agent)
.claude/              # Claude Code only: settings, hooks, rules
justfile              # Common task runner recipes
pyproject.toml        # Ansible / tooling dependencies (uv-managed)
```

---

## Common Commands

```bash
# Setup (one-time)
just setup

# Ansible
just inventory                    # Validate inventory
just ansible-ping                 # Reachability check
just provision                    # Provision/reconcile all hosts
just provision-host <host>        # One host; add --check --diff for a dry run
just provision-check              # Dry run of every host; changes nothing
just preflight                    # Pre-provision checks
just lint                         # ansible-lint
just firewall-apply <host>        # Firewall tasks only — never restarts K3s

# Validation
just validate-local               # Inventory, secrets, kustomize build, tests, generated files, hooks
just validate-gitops-build        # kustomize build all roots
just validate-flux                # Roots, dependencies, revisions and releases (--json)
just cluster-identity             # Confirm the target before live checks
just validate-cluster             # --quick, --full, --json
just capacity                     # Working sets and headroom. --offline and --json supported
just validate-network             # Host-local network checks — must run ON a node
just secrets-check                # Every kind: Secret must be SOPS-encrypted
just hooks-check                  # Assert the git hooks are installed
just drift                        # Report docs/scripts vs reality (advisory)
just pre-push-check               # Everything runnable without the cluster
just test                         # pytest

# Cluster inspection
just nodes                        # kubectl get nodes -o wide
just pods                         # kubectl get pods -A
just pods-ns <ns>                 # Pods in a namespace
just flux-status                  # flux get all -A
just flux-reconcile                # Reconcile infra -> databases -> apps, then validate
just flux-reconcile-only <name>    # Reconcile one kustomization

# Agent platform (see .claude/rules/agent-platform.md)
just agent state                  # Flux, platform pods, agents, releases, sandboxes, open PRs
just agent ls                     # Each agent and the release `run` would use
just agent run <agent> --task ".."  # One ordinary session; report lands in ~/.local/state/kubani/agent-runs
just agent sync|stage|approve     # Release lifecycle, each step gated (docs/infrastructure/configuration/agent-operations.md)

# Pre-commit
just check                        # Run all pre-commit hooks
```

Always set kubeconfig explicitly: `KUBECONFIG=/home/al/.kube/config kubectl ...`

---

## Cluster Architecture

The cluster runs on a single LAN site, with K3s bound to Tailscale. Key invariants:

- **Topology labels** drive workload placement — use `topology.kubani.io/` labels, not hostnames
- **Service tiers**: core (always on) → platform (always on) → optional (`replicas: 0` by default)
- **Storage**: Longhorn for stateful data, `local-path` for caches and for the model weights on sparky, NAS for backups and shared data
- **Network**: default-deny ingress in every operational namespace; explicit allow rules for each cross-namespace path
- **Tailscale recovery**: K3s is bound to Tailscale via systemd drop-in — automatic route recovery on Tailscale restart

See [Cluster Stability Reference](docs/infrastructure/cluster/cluster-stability.md) for the full reference.

---

## External Services

| Service | URL |
|---------|-----|
| AI gateway (models; no key checked) | https://ai.almckay.io/v1 |
| vLLM (LLM) | https://llm.almckay.io/v1 |
| vLLM (Embeddings) | https://embeddings.almckay.io/v1 |
| Qdrant | https://qdrant.almckay.io |
| FalkorDB (graph) | redis://falkordb.almckay.io:6380 |
| Redis | redis://redis.almckay.io:6379 |
| Temporal | temporal.almckay.io:7233 |
| Container registry | registry.almckay.io |

---

## Workflow

1. **Edit manifests / playbooks**
2. **Validate locally** — `just validate-local` and any relevant `just lint` / `just check`
3. **Before pushing** — `just pre-push-check`. Address anything `just drift`
   reports: either the documentation is stale or the cluster is.
4. **Commit, push and open a pull request** when the operator asks — Flux reconciles `main` after the merge
5. **Verify** — `just flux-status`, watch the affected namespace, check `kubectl rollout status` if needed

For non-image manifest changes (env vars, resources, probes, network policies, etc.), edit the YAML directly. There is no longer a `kubani` CLI in this repo — image versioning and shipping happen in the workstreams that own each workload.

---

## Skills

A skill is the procedure for one task. They live in
[.agents/skills/](.agents/skills/), one directory each, in the
[Agent Skills](https://agentskills.io/specification) format; the conventions
are in [.agents/skills/README.md](.agents/skills/README.md). Before starting a
task in this table, read the skill's `SKILL.md` and follow it. Its "Hand off"
section names the skill that comes next.

| Task | Start with |
|---|---|
| Change anything under `infrastructure/gitops/` | `gitops-change` |
| Deploy a new service, or create a namespace for one | `new-service` |
| Add, change, read or rotate a Secret | `sops-secret` |
| A credential is found in plaintext, or may have leaked | `secret-leak-response` |
| About to commit or push any change | `change-preflight` |
| Check the running cluster, or whether a merged change landed | `cluster-health` |
| Something is failing and the cause is not known | `troubleshoot` |
| Add a new agent to the agent platform | `agent-onboard` |
| Change how a model is served, or measure whether inference got slower | `inference-release` |
| A vLLM engine has stalled or crashed and is about to be restarted | `incident-capture` |
| An OS, driver or kernel update on a node that serves vLLM | `host-maintenance` |
| Change what Ansible manages on a host, join a node, or check the hosts against the inventory | `host-provision` |
| Upgrade or reconfigure Authentik, PostgreSQL, Longhorn, the gateway, Traefik, cert-manager or Kyverno | `platform-release` |
| Check the PostgreSQL backups, run a restore drill, or respond to lost data | `postgres-restore` |
| Put a model behind the AI gateway, or point a client at it | `gateway-onboard` |
| Put Authentik in front of a service, or edit an Authentik blueprint | `authentik-app` |

---

## Rules

[.claude/rules/](.claude/rules/) holds the rules by area. Claude Code loads
each one when it touches a matching file. Any other agent: read the matching
file before changing that area.

| Rule | Applies to |
|---|---|
| `secrets.md` | Every change |
| `commits.md` | Every commit |
| `kubernetes.md` | Any `kubectl` use |
| `gitops.md` | `infrastructure/gitops/` |
| `auth.md` | Authentication, Authentik, the gateway |
| `agent-platform.md` | Agents, tenants, the agent platform |

---

## Guards

These apply to every tool:

- The pre-commit and pre-push git hooks and CI refuse an unencrypted
  Kubernetes Secret. `just hooks-check` confirms the hooks are installed in
  this clone; `just pre-push-check` runs everything that needs no cluster.
- Never read, print or copy `age.key`. Pass it to SOPS by path only
  (`SOPS_AGE_KEY_FILE=age.key sops ...`).
- Cluster state changes go through `infrastructure/gitops/` and Flux. Use
  `kubectl` to inspect, and to write only where
  [.claude/rules/kubernetes.md](.claude/rules/kubernetes.md) says direct
  writes are expected.

`.claude/settings.json` and the scripts in `.claude/hooks/` enforce part of
this for Claude Code; the boundary is described in
[docs/infrastructure/operations/claude-guards.md](docs/infrastructure/operations/claude-guards.md).
Other tools do not run those hooks, so the same boundary is yours to keep by
hand: when an action is on that document's blocked list, stop and hand the
command to the operator.

---

## Plans

Plans live in `docs/plans/` organized by stage:
```
ideas/ → active/ → archive/
```
Create new plans in `ideas/` with `YYYY-MM-DD-<name>.md` format.

---

## Getting Help

1. Read the skill for the task (table above)
2. Read the rule for the area (table above)
3. Read [docs/infrastructure/README.md](docs/infrastructure/README.md) for the runbook hub
4. Read [docs/troubleshooting/](docs/troubleshooting/) for known issues
