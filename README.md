# Kubani

Kubani is the repository for the homelab cluster itself: provisioning, GitOps, and operations.

- `infrastructure/ansible/` for host bootstrap and K3s provisioning
- `infrastructure/gitops/` for Flux-managed manifests
- `infrastructure/scripts/` for infra helpers and validation
- `docs/infrastructure/` and `docs/troubleshooting/` for runbooks
- `docs/plans/` for design plans (`ideas/`, `active/`, `archive/`)

Runtime code, MCP server implementations, and UI code live in other repositories; see [repository scope](docs/infrastructure/repository-scope.md).

## Quick Start

```bash
mise install
uv sync --group dev
just ansible-deps
uv run pre-commit install

cp infrastructure/ansible/inventory/hosts.yml.example infrastructure/ansible/inventory/hosts.yml
cp infrastructure/ansible/inventory/group_vars/all.yml.example infrastructure/ansible/inventory/group_vars/all.yml

just inventory
just provision
just validate-local
```

## Common Commands

```bash
just inventory             # Validate Ansible inventory
just ansible-deps          # Install required Ansible collections locally
just ansible-ping          # Check Ansible reachability
just provision             # Provision or reconcile the cluster
just upgrade-k3s           # Explicitly allow a planned K3s version upgrade
just bootstrap-flux        # Explicitly install Flux controllers and root objects
just repair-flux-bootstrap # Explicitly repair Flux bootstrap drift
just upgrade-flux-cli      # Explicitly allow a Flux CLI version upgrade
just upgrade-flux-controllers # Explicitly allow Flux controller upgrades
just provision-host strix  # Provision one host
just check                 # Run pre-commit hooks against changed files
just check-all             # Run pre-commit hooks against the full repository
just skill-gate            # Replay routing, answer and safety checks for every skill
just skill-eval            # Optional static skill quality and compatibility checks
just skill-eval-cases      # Validate SkillEvaluator datasets without running agents
just skill-pairs cluster-health main  # Opt-in advice trials using Kubani inference
just validate-local        # Inventory, secrets, builds, tests, skill gate and generated files
just test-infrastructure-policy # Test shared-service and retirement policy
just cluster-identity      # Confirm the target before live checks
just validate-cluster --full # Add node and certificate checks. Use --quick for Kubernetes only
just validate-flux         # Every root, source revisions, releases and dependencies
just capacity              # Live working sets and headroom, or --offline for policy only
just live-service-probes   # Read-only live service interaction probes
just flux-status           # Show Flux resources
just flux-reconcile        # Reconcile Flux stack, then validate Flux and live probes
just post-reconcile-validate # Validate Flux readiness and live service probes
just nodes                 # Show Kubernetes nodes
```

## Repository Layout

```text
.
├── infrastructure/
│   ├── ansible/
│   ├── gitops/
│   ├── mcp/
│   ├── registry/
│   └── scripts/
├── docs/
│   ├── infrastructure/
│   ├── plans/
│   └── troubleshooting/
├── tests/
├── .agents/skills/
├── AGENTS.md
├── justfile
├── .mise.toml
└── pyproject.toml
```

## Working with coding agents

[AGENTS.md](AGENTS.md) is the one instruction file for every coding agent; Claude Code and Codex both read it. The procedures are skills under [.agents/skills/](.agents/skills/), which `.claude/skills` links to so both tools load the same files. The guards that apply to every tool are the git hooks and CI, described in [docs/infrastructure/operations/claude-guards.md](docs/infrastructure/operations/claude-guards.md).
