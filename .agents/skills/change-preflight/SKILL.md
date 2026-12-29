---
name: change-preflight
description: Local pre-commit and pre-push validation of repository files. Covers missing Git hooks, tests, stale generated files, drift reports and recovery order before publishing a branch.
---

# Change preflight

Run every gate that can pass or fail before a change is pushed, and report
each one. The standard sequence is `just pre-push-check`, `just drift`,
`just check`.

## When to use

Use before committing or pushing and when interpreting repository checks.
When reviewing a log, use only the supplied evidence. Never infer a pass
from the order in which gates normally run.
Name the exact recipes in order for any retry. If pytest fails, later gates
remain unverified until a fresh run succeeds.

This checks the change, not the cluster. For the state of the running
cluster use `cluster-health`.

## Before you start

- The change is in the working tree, committed or not.
- Work from the repository root.
- A kubeconfig is optional. Without one, step 2 skips its cluster
  comparisons and says so.

## Steps

Choose the hook scope carefully. `just hooks-check` only confirms hook
installation. `just check` examines changed and untracked files, so a clean
tree gives no evidence about committed files. Use `just check-all` to run
the pre-commit hooks across the entire checkout.

1. `just pre-push-check`. About two minutes; it stops at the first failure.
   It runs, in order:

   | Gate | Recipe | Fails when |
   |---|---|---|
   | Git hooks | `just hooks-check` | The pre-commit or pre-push hook is not installed in this clone |
   | Inventory | `just inventory` | The Ansible inventory does not parse |
   | Secrets | `just secrets-check` | A `.enc.yaml` is not encrypted, or any `kind: Secret` holds a plain value |
   | Manifests | `just validate-gitops-build` | A root that Flux reconciles does not build |
   | Tests | `just test` | Any pytest case fails |
   | Skill evaluations | `just skill-gate` | Invalid cases, stale evidence, a safety flag or a failed regression |
   | Generated files | `just mcp-check`, `just registry-feed-check`, `just agent-check-sync` | A generated file is older than its source |
   | Drift, offline | `just drift-offline` | Never; it reports |

2. `just drift`. The same drift report with the cluster comparisons
   included. It is advisory and exits 0 whatever it finds.
3. `just check`. The pre-commit hooks on the changed and untracked files. If
   a formatter rewrites a file, earlier results no longer describe the
   proposed change. Follow the full recovery sequence below.

When a gate fails, inspect any rewritten files, fix the cause and restart
with `just pre-push-check`, then `just drift`, then `just check`. Repeat the
full sequence after any further rewrite. Stop once it passes without edits.
For a readiness check, report the result and stop there.

| Failure | Fix |
|---|---|
| A hook is `MISSING` | `uv run pre-commit install`; it installs both hooks |
| Secrets | Stop. Do not commit. Encrypt the file with `sops-secret`. If the value is already in a commit, follow `secret-leak-response` |
| Manifests | The output names the root and the kustomize error; fix the manifest |
| Skill evidence stale | Review the affected inputs and refresh the paired results as described in `.agents/skills/README.md` |
| MCP registry not current | `just mcp render --write`, review the generated diff and rerun the gates before committing |
| Agent registry feed not current | `just registry-feed render --write`, review the generated diff and rerun the gates before committing |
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

Commit and push when the operator has asked for that. Once the pull request
is merged and Flux has applied it, `cluster-health` shows whether it landed;
carry the merge commit to it.

## Gotchas

- `just preflight` is something else: the Ansible pre-provision play against
  the hosts. The recipe for this skill is `just pre-push-check`.
- Git hooks are state of the clone, not of the repository. A fresh clone has
  none until `just setup` runs; until then, nothing on that machine is
  checked automatically. Worktrees share the hooks of the clone they belong to.
- Drift never blocks a push, which makes it easy to skip. The report is the
  only check that compares the documents with the manifests and the cluster.
