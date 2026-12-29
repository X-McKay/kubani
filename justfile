set shell := ["bash", "-eu", "-o", "pipefail", "-c"]
# Recipes that forward `*ARGS` to a CLI read "$@" so quoted arguments survive.
set positional-arguments

inventory_file := "infrastructure/ansible/inventory/hosts.yml"
ansible_dir := "infrastructure/ansible"

# .mise.toml sets these three, but only in a shell where mise is active and has
# been told to trust this checkout; a new worktree and most agent shells are
# neither. Without them uv builds the environment on the newest Python it
# finds, where ansible-lint refuses ansible-core 2.18, and the playbooks cannot
# find their roles and collections. infrastructure/ansible/ansible.cfg is not
# read: the recipes run from the repository root.
export UV_PYTHON := env_var_or_default("UV_PYTHON", "3.12")
export ANSIBLE_ROLES_PATH := env_var_or_default("ANSIBLE_ROLES_PATH", "infrastructure/ansible/roles")
export ANSIBLE_COLLECTIONS_PATH := env_var_or_default("ANSIBLE_COLLECTIONS_PATH", ".ansible/collections:" + env_var("HOME") + "/.ansible/collections:/usr/share/ansible/collections")

default:
    @just --list --unsorted

setup:
    mise install
    uv sync --group dev
    just ansible-deps
    uv run pre-commit install

ansible-deps:
    mkdir -p .ansible/collections
    uv run ansible-galaxy collection install -r infrastructure/ansible/requirements.yml -p .ansible/collections

inventory:
    uv run ansible-inventory -i {{inventory_file}} --list >/dev/null
    @echo "Inventory is valid"

ansible-ping:
    uv run ansible all -i {{inventory_file}} -m ping

preflight:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/preflight_checks.yml

site:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/site.yml

provision:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/provision_cluster.yml

upgrade-k3s:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/provision_cluster.yml -e k3s_allow_upgrade=true

bootstrap-flux:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/bootstrap_flux.yml

repair-flux-bootstrap:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/bootstrap_flux.yml -e gitops_allow_bootstrap_repair=true

upgrade-flux-cli:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/bootstrap_flux.yml -e gitops_bootstrap_enabled=false -e flux_cli_allow_upgrade=true

upgrade-flux-controllers:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/bootstrap_flux.yml -e gitops_allow_flux_upgrade=true

# ARGS go to ansible-playbook: `just provision-host strix --check --diff` is a
# dry run of one host; the control plane's approval flags are passed with -e.
provision-host host *ARGS:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/provision_cluster.yml --limit {{host}} {{ARGS}}

add-node host:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/add_node.yml --limit {{host}}

bootstrap-node host:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/bootstrap_node.yml --limit {{host}}

ssh-keys:
    ./infrastructure/scripts/setup_ssh_keys.sh

known-hosts-refresh:
    bash ./infrastructure/scripts/refresh_known_hosts.sh

# Store the existing Ansible Vault password in the macOS Keychain, where
# infrastructure/ansible/vault_password.sh reads it on every Ansible run.
# Prompts for the password; -U replaces an existing entry. Does not touch
# the vault file: use `ansible-vault rekey` for that.
vault-setup:
    security add-generic-password -s ansible-vault -a "$USER" -U -w

sudo-bootstrap:
    ./infrastructure/scripts/setup_passwordless_sudo.sh

connectivity:
    ./infrastructure/scripts/check_connectivity.sh

secrets-check:
    find infrastructure -name '*.enc.yaml' -print0 | xargs -0 ./infrastructure/scripts/pre-commit/check-sops-encryption.sh
    # Whole-tree scan, not just changed files: a plaintext Secret that is
    # already committed is invisible to the pre-commit hooks forever.
    uv run python infrastructure/scripts/pre-commit/check-plaintext-secrets.py --all

# Report drift between what the repo claims and what exists. Advisory.
drift:
    uv run python infrastructure/scripts/check_drift.py

drift-offline:
    uv run python infrastructure/scripts/check_drift.py --no-cluster

# Assert the local clone is actually protected. `just setup` installs the git
# hooks, but nothing used to verify they were installed — and on at least one
# clone they were not, so every secret scan depended on someone typing
# `just check` by hand.
hooks-check:
    #!/usr/bin/env bash
    set -euo pipefail
    # Git hooks are per-clone developer state. CI checks out fresh every run, so
    # there is nothing to assert and nothing a hook would protect -- CI runs the
    # same scans directly. Asserting here would fail every scheduled audit for a
    # reason unrelated to system health.
    if [ -n "${CI:-}" ]; then
        echo "  git hooks: skipped (CI runs the scans directly)"
        exit 0
    fi
    missing=0
    for hook in pre-commit pre-push; do
        hook_path="$(git rev-parse --git-path "hooks/$hook")"
        if [ -f "$hook_path" ] && grep -q pre-commit "$hook_path" 2>/dev/null; then
            echo "  $hook hook: installed"
        else
            echo "  $hook hook: MISSING"
            missing=1
        fi
    done
    if [ "$missing" -ne 0 ]; then
        echo ""
        echo "Run 'uv run pre-commit install' (or 'just setup') to install them."
        exit 1
    fi

# Everything that can run without touching the cluster. Named pre-push rather
# than preflight because `preflight` is already the Ansible pre-provision play.
pre-push-check: hooks-check validate-local drift-offline

# Build every root Flux reconciles (the `path:` of each flux-system Kustomization); CI runs the same script.
validate-gitops-build:
    ./infrastructure/scripts/validate_gitops_build.sh

# The whole suite via pytest; args forward, e.g. `just test tests/test_agent_ops.py -k name` (conftest fails on an empty test file).
test *ARGS:
    uv run --locked python -B -m pytest "$@"

# Keep the static checks and the advice grader on the same version.
skill_evaluator_version := "1.5.0"

# Fast catalog feedback. Add a skill name to focus on one procedure.
skill-eval skill="":
    uvx --from "skillevaluator[security]=={{skill_evaluator_version}}" skillevaluator validate ".agents/skills/$1" \
        --tiers 1 --no-llm --checks schema,quality,lint,unicode,harness --harness codex,claude-code \
        --report json,html --output-dir tmp/skill-evals/quality

# Full default Tier 1 scan. Preserve failures and keep reports local.
skill-scan skill="":
    uvx --from "skillevaluator[security]=={{skill_evaluator_version}}" skillevaluator validate ".agents/skills/$1" \
        --tiers 1 --no-llm --harness codex,claude-code --continue-on-failure \
        --report json,html --output-dir tmp/skill-evals/scan

# Validate all authored behavior cases without launching an agent.
skill-eval-cases:
    for cases in .agents/skills/*/evals/evals.json; do \
        uvx --from "skillevaluator[tier3]=={{skill_evaluator_version}}" skillevaluator tier3 validate "${cases%/evals/evals.json}" --strict; \
    done

# Regrade reviewed answers without model or cluster access.
skill-gate: skill-eval-cases
    uv run --no-project --with "skillevaluator[tier3]=={{skill_evaluator_version}}" python -Es infrastructure/scripts/skill_eval.py

# Opt in to repeated advice-only comparisons on Kubani. No command tools.
skill-pairs skill model="main":
    uv run --no-project --with "skillevaluator[tier3]=={{skill_evaluator_version}}" python -Es infrastructure/scripts/skill_eval.py --live "$1" --model "$2"

test-infrastructure-policy:
    just test tests/test_postgres_backup_recovery.py tests/test_authentik_upgrade_rehearsal.py tests/test_authentik_live_upgrade.py tests/test_live_service_probes.py tests/test_temporal_db_init.py tests/test_inference_compare.py tests/test_inference_bench_auth.py tests/test_tenant_signers.py tests/test_arc_dind_mtu.py tests/test_t17_operator.py

# Docker-only local regression; no kubeconfig, JWT or real model required.
test-inference-completion-bound:
    RUN_GATEWAY_IMAGE_TESTS=1 just test tests/test_inference_completion_bound.py

validate-flux *ARGS:
    ./infrastructure/scripts/validate_kustomizations.sh "$@"

validate-cluster *ARGS:
    ./infrastructure/scripts/validate_cluster.sh "$@"

# Distinct from validate-cluster, which is kubectl-based and runs from
# anywhere. Host-local network validation: must run ON a node, since it
# reads that host's routes, UFW state and iptables chains.
validate-network:
    ./infrastructure/scripts/validate-cluster-network.sh

# NOT provision_cluster.yml: its prerequisites include_role is tagged `prerequisites`
# and include_role is dynamic, so --tags firewall never reaches firewall.yml. A
# provisioning run can also restart K3s, and rig0 is the operator's workstation.
# ARGS is variadic so `just firewall-apply rig0 --check --diff` works.
# Apply only the firewall tasks, via a dedicated playbook.
firewall-apply host *ARGS:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/firewall.yml --limit {{host}} {{ARGS}}

# Dry-run provisioning across all nodes. Reports configuration drift and proves
# the provisioning path still works. Changes nothing on a host.
# For one host: `just provision-host <host> --check --diff`.
provision-check:
    uv run ansible-playbook -i {{inventory_file}} {{ansible_dir}}/playbooks/provision_cluster.yml --check --diff

live-service-probes *ARGS:
    ./infrastructure/scripts/live_service_probes.py "$@"

live-service-probes-internal:
    ./infrastructure/scripts/live_service_probes.py --internal-only

post-reconcile-validate: validate-flux live-service-probes

validate-local: inventory secrets-check validate-gitops-build test skill-gate mcp-check registry-feed-check agent-check-sync hooks-check

validate: validate-local validate-cluster

# Fail fast if kubectl is pointed at the wrong cluster, so the checks below
# cannot pass while asserting nothing about kubani.
cluster-identity:
    ./infrastructure/scripts/check-cluster-identity.sh

# Everything that asserts the running system matches what is declared.
# This is what the scheduled audit runs; keep it as the single entry point so
# the scheduler stays a dumb transport.
# provision-check is deliberately still excluded: its drift output needs to be
# stable and explainable across several manual runs before it is allowed to fail
# a scheduled job. Adding it later is a one-word change with no workflow edit.
audit: cluster-identity validate validate-network live-service-probes

# ARGS go to ansible-lint. The pre-commit hook calls this recipe, so it lints
# with the same Python and roles path as a run by hand.
lint *ARGS:
    uv run ansible-lint infrastructure/ansible {{ARGS}}

check:
    @mapfile -d '' -t files < <( \
        { \
            git diff -z --name-only --diff-filter=ACMR HEAD; \
            git ls-files -z --others --exclude-standard; \
        } | sort -zu \
    ); \
    if (( ${#files[@]} == 0 )); then \
        uv run pre-commit run; \
    else \
        uv run pre-commit run --files "${files[@]}"; \
    fi

check-all:
    uv run pre-commit run --all-files

nodes:
    kubectl get nodes -o wide

pods:
    kubectl get pods -A

pods-ns namespace:
    kubectl get pods -n {{namespace}}

flux-status:
    flux get all -A

flux-reconcile-only target:
    flux reconcile kustomization {{target}} -n flux-system --with-source

flux-reconcile:
    just flux-reconcile-only infrastructure
    just flux-reconcile-only databases
    just flux-reconcile-only apps
    just post-reconcile-validate

# Inference release benchmarks (docs/infrastructure/inference/release-process.md).
# profile: main | fast. Extra args go to bench.py, e.g. --suites perf,sleepwake --soak-seconds 300
inference-bench profile label *ARGS:
    ./infrastructure/scripts/inference_bench/run_in_cluster.sh {{profile}} {{label}} {{ARGS}}

# Compare a result against the profile's promoted baseline (benchmarks/<profile>/BASELINE).
inference-compare profile candidate *ARGS:
    uv run python infrastructure/scripts/inference_bench/compare.py \
      "docs/infrastructure/inference/benchmarks/{{profile}}/$(cat docs/infrastructure/inference/benchmarks/{{profile}}/BASELINE)" \
      {{candidate}} {{ARGS}}

# Make a result the profile's baseline, after the change it measures is accepted.
inference-promote profile result:
    test -f {{result}}
    basename {{result}} > docs/infrastructure/inference/benchmarks/{{profile}}/BASELINE
    @echo "baseline for {{profile}}: $(cat docs/infrastructure/inference/benchmarks/{{profile}}/BASELINE)"

# Pre-pull a candidate vLLM image on the inference node and check modules/flags exist.
inference-preflight image *ARGS:
    ./infrastructure/scripts/inference_bench/image_preflight.sh {{image}} {{ARGS}}

# Write the manifest of a new model release of an engine (infrastructure/registry/models/README.md).
# e.g. just inference-manifest --engine fast --name <name> [--weights-revision R] [--benchmark F] [--change-record F] [--tool-calling true|false]
inference-manifest *ARGS:
    uv run --locked python infrastructure/scripts/ops/model_release.py new {{ARGS}}

# Operations (docs/infrastructure/README.md#operations)

# engine: main | fast. Pass --no-capture to skip the incident-capture reminder
# (for a second attempt in the same incident).
# Restart a vLLM engine by deleting its pod (never `rollout restart`), wait for rollout, then one real completion through the broker.
inference-restart engine *ARGS:
    ./infrastructure/scripts/ops/inference_restart.sh {{engine}} {{ARGS}}

# engine: main | fast. Never restart first — see .agents/skills/incident-capture/SKILL.md.
# Capture forensics (pod state, logs, events, /metrics, GPU Xid history) for a vLLM engine before restarting it.
incident-capture engine:
    ./infrastructure/scripts/ops/incident_capture.sh {{engine}}

# Non-zero exit if any node is over its ceiling. Pass --offline to print the
# ledger only, no cluster access.
# Compare live node memory and per-namespace requests against docs/infrastructure/cluster/capacity.md.
capacity *ARGS:
    uv run python infrastructure/scripts/ops/capacity.py "$@"

# host: e.g. sparky. mode: pre | post. See .agents/skills/host-maintenance/SKILL.md.
# Does not drain automatically — sparky's vLLM engines use Recreate, and when
# to let them stop is the operator's call.
# Pre/post checklist for a host maintenance window (driver/kernel/OS update): cordon + checks, or uncordon + verify.
node-maintenance host mode:
    ./infrastructure/scripts/ops/node_maintenance.sh {{host}} {{mode}}

# Writes infrastructure/gitops/apps/ai-gateway/keys/<name>.enc.yaml and prints
# the kustomization line and auth-inventory row to fill in. Never prints the key.
# Generate an agentgateway virtual key and SOPS-encrypt it into the gateway's keys directory.
gateway-key name:
    ./infrastructure/scripts/ops/gateway_key.sh {{name}}

# No subcommand prints a value, and a read that fails is an error (exit 2),
# never a result. See .agents/skills/sops-secret/SKILL.md.
#   just secret-value compare <file> <key> <namespace> <secret> [<cluster key>]
#   just secret-value compare-files <file> <key> <second file> [<second key>]
#   just secret-value copy <file> <key> <second file> [<second key>]
#   just secret-value generate <file> <key>
#   just secret-value check <file>
# Compare, copy, generate or check a value in a SOPS-encrypted Secret without showing it.
[no-exit-message]
secret-value *ARGS:
    @uv run python infrastructure/scripts/ops/secret_value.py {{ARGS}}

# Edits infrastructure/gitops/apps/postgres-backup/restore-verification.yaml
# and nothing else: the verifier Job runs once, and Flux creates a new one only
# when its script's digest changes. The drill runs after the change is merged.
# See .agents/skills/postgres-restore/SKILL.md.
# Stage a PostgreSQL restore drill: date the verifier script and rename its ConfigMap and Job to the new digest.
restore-drill-stage *ARGS:
    uv run python infrastructure/scripts/ops/restore_drill.py {{ARGS}}

# Read-only: each mounted blueprint with its status and last apply time, each
# application with its provider, and the providers the embedded outpost serves.
# What Authentik holds, for checking a blueprint change after Flux has applied it.
authentik-status:
    ./infrastructure/scripts/ops/authentik_status.sh

# Active Alertmanager alerts and silences (Phase 0 monitoring stack).
alerts:
    ./infrastructure/scripts/ops/alerts.sh

# Substitutes SERVICE_NAME and SERVICE_NAMESPACE. What to fill in next is
# .agents/skills/new-service/SKILL.md.
# Scaffold a new service from infrastructure/gitops/_templates/service/ into infrastructure/gitops/apps/<name>/.
new-service name namespace:
    ./infrastructure/scripts/ops/new_service.sh {{name}} {{namespace}}

# One non-secret registry entry per supported MCP server. Identity writes require apply.
mcp *ARGS:
    uv run --locked python infrastructure/scripts/ops/mcp-registry.py {{ARGS}}

mcp-check:
    uv run --locked python infrastructure/scripts/ops/mcp-registry.py render --check
    uv run --locked python infrastructure/scripts/ops/mcp-registry.py check

# The Agent Registry's catalog feed, rendered from infrastructure/registry/ and the manifests: render --write | render --check
registry-feed *ARGS:
    uv run --locked python -B infrastructure/scripts/ops/registry_feed.py {{ARGS}}

registry-feed-check:
    uv run --locked python -B infrastructure/scripts/ops/registry_feed.py render --check

test-mcp-registry:
    just test tests/test_mcp_registry*.py tests/test_db_admin_identity.py tests/test_db_admin_gateway.py tests/test_db_admin_release.py tests/test_db_admin_backend.py

# Local compatibility only; --live adds read-only MCP registration evidence. --source PATH defaults to KUBANI_AGENT_SOURCE.
agent-preflight AGENT *ARGS:
    uv run --locked python -B infrastructure/scripts/ops/agent-preflight.py {{AGENT}} {{ARGS}}

test-agent-preflight:
    just test tests/test_agent_preflight.py

# run AGENT: when the release requires delegation, signs the person in at this terminal, or waits for `consent AGENT --session ID` from theirs. consent --check AGENT: reports whether the token would be accepted for deposit and deposits nothing. PyJWT, which verifies the sign-in, is a locked project dependency, so every subcommand starts from the locked environment alone.
# Applied agents: state | ls | register | tenant add NAME / check / sync | run AGENT --task ... | status [--receipt] | wait/cancel --receipt | consent AGENT --session ID | consent --check AGENT | sync | check-sync | stage | approve | authority take/return AGENT | rollback/pin/unpin/disable/enable/evaluate AGENT | revoke AGENT RELEASE. register and sync take --source PATH, or read KUBANI_AGENT_SOURCE when it is not given; the checkout's origin must be the repository the agent is synced from
agent *ARGS:
    KUBECONFIG=${KUBECONFIG:-/home/al/.kube/config} uv run --locked python -B infrastructure/scripts/ops/agent-ops.py "$@"

# Every committed Agent matches its sync header (offline; add --source PATH to compare with the source checkout).
agent-check-sync *ARGS:
    uv run --locked python -B infrastructure/scripts/ops/agent-ops.py check-sync "$@"

test-agent-ops:
    just test tests/test_agent_ops*.py tests/test_agent_tenant.py
