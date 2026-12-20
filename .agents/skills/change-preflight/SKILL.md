---
name: change-preflight
description: Use before committing or pushing any change to this repository, or when asked to run the preflight, the pre-push checks or the gates. Runs every check that needs no cluster (git hooks installed, secrets encrypted, inventory, kustomize builds, tests, generated files current), then the drift report and the changed-file hooks, and reports the result of each.
---

# Change preflight

Run every gate that can pass or fail before a change is pushed, and report
each one. CI runs the same checks after the push; running them here finds the
failure first.

## When to use

Before the commit and push of any change, and whenever asked to run the
preflight or the pre-push checks.

This checks the change, not the cluster. For the state of the running
cluster use `cluster-health`.

## Before you start

- The change is in the working tree, committed or not.
- Work from the repository root.
- A kubeconfig is optional. Without one, step 2 skips its cluster
  comparisons and says so.

## Steps

1. `just pre-push-check`. About two minutes; it stops at the first failure.
   It runs, in order:

   | Gate | Recipe | Fails when |
   |---|---|---|
   | Git hooks | `just hooks-check` | The pre-commit or pre-push hook is not installed in this clone |
   | Inventory | `just inventory` | The Ansible inventory does not parse |
   | Secrets | `just secrets-check` | A `.enc.yaml` is not encrypted, or any `kind: Secret` holds a plain value |
   | Manifests | `just validate-gitops-build` | A root that Flux reconciles does not build |
   | Tests | `just test` | Any pytest case fails |
   | Generated files | `just mcp-check`, `just registry-feed-check`, `just agent-check-sync` | A generated file is older than its source |
   | Drift, offline | `just drift-offline` | Never; it reports |

2. `just drift`. The same drift report with the cluster comparisons
   included. It is advisory and exits 0 whatever it finds.
3. `just check`. The pre-commit hooks on the changed and untracked files. A
   formatting hook may rewrite a file and fail; run it again until it passes
   without changing anything.

When a gate fails, fix the cause and start again from step 1:

| Failure | Fix |
|---|---|
| A hook is `MISSING` | `uv run pre-commit install`; it installs both hooks |
| Secrets | Stop. Do not commit. Encrypt the file with `sops-secret`. If the value was ever committed, follow "If You Discover a Secret in Git" in `.claude/rules/secrets.md` |
| Manifests | The output names the root and the kustomize error; fix the manifest |
| MCP registry not current | `just mcp render --write`, and commit what it writes |
| Registry feed not current | `just registry-feed render --write`, and commit what it writes |
| Agent sync header | The output names the agent; `just agent sync <agent> --source <checkout>` rewrites it from the agent's source |
| Drift reported | Decide which side is wrong, the document or the cluster, and fix that side. Do not silence the report |

## Verify

Every command in steps 1 to 3 was seen to exit 0. Report each gate as passed
or failed, and list what drift was reported, with which side is stale. Do not
write "passing" for a gate whose exit status was not seen, and say when the
cluster comparisons were skipped.

## Approval points

None. Nothing here changes the cluster, commits or pushes.

## Hand off

Commit and push when the operator has asked for that. Once Flux has applied
the change, `cluster-health` shows whether it landed; carry the pushed commit
to it.

## Gotchas

- `just preflight` is something else: the Ansible pre-provision play against
  the hosts. The recipe for this skill is `just pre-push-check`.
- Git hooks are state of the clone, not of the repository. A fresh clone has
  none until `just setup` runs; until then, nothing on that machine is
  checked automatically. Worktrees share the hooks of the clone they belong to.
- `just check` looks only at changed and untracked files, so it has nothing
  to check once everything is committed. Run it before the commit, or use
  `just check-all` for the whole tree.
- Drift never blocks a push, which makes it easy to skip. The report is the
  only check that compares the documents with the manifests and the cluster.
