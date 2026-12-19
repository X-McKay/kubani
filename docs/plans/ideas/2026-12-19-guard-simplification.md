# Guard simplification: approval only for very high risk — 2026-12-19

**Status:** proposal, nothing applied. Requested by Al on 2026-12-19: simplify
the guards so Claude and Codex can work freely, with approval required only
for very high risk actions.

Claude does not apply this itself: every step below loosens a guard on Claude,
and that change is the operator's to make (or to give to a tool the guards do
not govern). The parts that only tighten or repair are already done: reads of
`age.key` are denied, the post-edit hook reports, and the hook tests run in
`just test` and CI.

## What is wrong today

- `pre-bash.sh` matches by substring over the whole command line, so it blocks
  an `echo`, a `grep` or a commit message that merely names a guarded command.
- It answers every guarded action with a hard block and "hand Al the command",
  so approval means copying a command into a terminal.
- It sees Bash only. The Kubernetes MCP tools can apply, delete, patch and
  scale in the same namespaces with no check.
- `permission-gate.sh` prints a form of answer the hooks reference no longer
  documents for `PermissionRequest`, and lists tools of servers that are not
  configured.
- `permissions.allow` has about 170 entries, many subsumed by others. In auto
  mode the broad ones are dropped on entry, so the list decides less than it
  appears to.

## The model

One hook decides three things and nothing else:

| Decision | Meaning | Mechanism |
|---|---|---|
| deny | never, in any mode | `permissionDecision: "deny"` with the reason |
| ask | very high risk: Al approves in the prompt | `permissionDecision: "ask"` |
| silent | everything else | normal flow: allow rules, or the classifier in auto mode |

A hook's "ask" reaches the permission prompt in auto mode too; in a headless
or `dontAsk` session it is denied, which is the behaviour wanted when nobody
is there. The hook never returns "allow": an allow from a settings hook skips
the auto-mode classifier, and its built-in protections are worth keeping.

### Deny

- `rm -rf` of `/`, `~` or `$HOME`; `mkfs`; `dd` or a redirect onto a block device.
- Force push to `main`, `master`, `production` or `release`.
- `kubectl rollout restart`: Flux reverts it mid-rollout. The reason names
  `kubectl delete pod` and `just inference-restart`.
- Any read or write of `age.key` (already a `permissions.deny` rule).

### Ask

| Class | Actions |
|---|---|
| Inference downtime | kubectl writes in `vllm`, except the `inference-bench` and `inference-preflight` transient objects; `just inference-restart`; `just node-maintenance` |
| Data and control plane | kubectl writes in `database`, `longhorn-system`, `flux-system`, `kube-system`, `kyverno` |
| Cluster-wide | delete of a namespace, PV, PVC or node; `delete --all` or `-A`; `drain`; writes to CRDs, webhook configurations, ClusterPolicies, ClusterRoles and bindings |
| GitOps control | `flux uninstall`, `flux delete` |
| Credentials | `kubectl create secret` or `token`, `age-keygen`, `cosign generate-key-pair`, `htpasswd`, the registry-user script, `rotate_sops_keys.sh`, `gh secret` or `variable` `set` or `delete` |
| Hosts | `systemctl daemon-reexec`; restart or stop of `k3s` or `k3s-agent`; reboot and shutdown; the K3s uninstall scripts; `ansible-playbook` without `--check`; the `just` recipes that run it (`provision*`, `site`, `upgrade-k3s`, `bootstrap-flux`, `repair-flux-bootstrap`, `upgrade-flux-*`, `add-node`, `bootstrap-node`) |
| Destructive SQL | `DROP DATABASE`, `DROP TABLE`, `DROP SCHEMA`, `TRUNCATE`, `FLUSHALL` passed to `psql`, `redis-cli` or `kubectl exec` |

No longer guarded: kubectl writes in `cache`, `ai-gateway`, `monitoring` and
`registry`. GitOps stays the rule there; it stops being a wall.

Open choice for Al: whether `gh pr merge` belongs on the ask list. Today the
classifier allows it "when the user asked for the merge".

## Changes

1. **One hook in Python**, `.claude/hooks/guard.py`, replacing `pre-bash.sh`,
   `permission-gate.sh` and `test-pre-bash.sh`. It matches in command
   position: split on `;`, `&&`, `||`, `|` and newlines outside quotes, drop
   leading `VAR=value` and wrappers (`sudo`, `env`, `timeout`, `nohup`,
   `xargs`), then judge `argv`. It recurses into `bash -c`, `ssh host ...` and
   `$(...)`, and ignores a heredoc body unless a shell reads it. For
   `kubectl ... -f file` with no `-n` it reads the namespaces from the file,
   which closes today's documented gap. It keeps the `logger` line that
   records each command in the journal.
2. **The same hook on the Kubernetes MCP tools**: matcher
   `^(Bash|mcp__.*[Kk]ubernetes.*)$`. The verb comes from the tool name, the
   namespace and kind from the arguments or the manifest text; a write whose
   namespace cannot be read asks. The argument shape of each tool is not
   documented, so log one real call of each before relying on it.
3. **Output in the documented form**: `hookSpecificOutput.permissionDecision`
   with `permissionDecisionReason`. The top-level `decision: "block"` in use
   today is deprecated for `PreToolUse`.
4. **`settings.json`**: the allow list shrinks to tool-level entries (`Bash`,
   `Read`, `Edit` on the checkouts and scratch space, `Skill`, `WebSearch`,
   the `WebFetch` domains, `mcp__kubernetes`, `mcp__playwright`). The entries
   that move to "ask" leave `permissions.deny`, because a deny rule cannot be
   approved: `gh variable set`, `gh secret set`, `systemctl daemon-reexec`,
   `flux uninstall`, `cosign generate-key-pair`. The `PermissionRequest` hook
   entry goes.
5. **`automode.rig0.json`**: the twelve narrow `allow` paragraphs become three:
   routine cluster work in any namespace the hook does not send for approval;
   builds, pushes, tags and pull requests on X-McKay repositories and
   `registry.almckay.io`; files under `/home/al/git` and the scratch space.
   One sentence states that the repository's hook gates the very high risk
   actions on its own. Install with `install_claude_guards.sh` as today.
6. **Tests** as a pytest table (`tests/test_claude_guard.py`): each row is a
   command or an MCP call and the expected decision. Carry over the 42 cases
   of `test-pre-bash.sh`, and add the false positives seen in use: an `echo`
   or `grep` that names a guarded command, a heredoc that quotes one, a
   commit message that mentions `DROP TABLE`.
7. **Docs**: rewrite `docs/infrastructure/operations/claude-guards.md` around
   the two lists above; update the boundary paragraph in
   `.claude/rules/kubernetes.md` and the last section of `AGENTS.md`.

## Codex and other tools

The hook governs Claude Code only. What holds for every tool is the git hooks,
CI and whatever the cluster itself refuses. If the ask list should bind Codex
as well, the durable place is the cluster: a kubeconfig for agents whose RBAC
cannot write to the six namespaces above, with the operator's own kubeconfig
kept for approved work. That is a separate decision and is not part of this
change.

## Verification

- The pytest table passes, including every carried-over case.
- In a rig0 session after the change: a `grep` for a guarded script name runs;
  `kubectl delete pod -n vllm ...` prompts; `kubectl apply` in `monitoring`
  runs; a force push to `main` is denied.
- `claude auto-mode config` lists the three homelab entries.
