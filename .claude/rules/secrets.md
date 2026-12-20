# Secret Management Rules

When working with secrets and encryption:

## Critical Rules

- **NEVER** create or modify files containing plaintext secrets
- **NEVER** commit `sops-age-secret.yaml` - it must only be applied via kubectl from stdin
- **NEVER** commit age key files (`age.key`, `*.agekey`, etc.)
- **ALWAYS** encrypt secrets with SOPS before committing (use `.enc.yaml` extension)
- **ALWAYS** verify SOPS files contain `sops:` and `age:` metadata before committing
- **NEVER** print a decrypted value, or redirect one into a file inside the repository
- **ALWAYS** restart the consuming workload after a rotation: a value read as an env var does not reach a running pod
- **ALWAYS** stop and tell the operator when a credential is found in plaintext in git, a log, a document or the conversation

## Age Key Management

- Age private keys live in `age.key` (gitignored)
- Age public keys go in `.sops.yaml`
- To apply SOPS key to cluster: `cat <<EOF | kubectl apply -f -` (stdin only, never write to file)
- Backup old keys with date suffix: `age.key.old.YYYYMMDD` (gitignored via `*.key.*`)

## Working with Secrets

Follow `.agents/skills/sops-secret/SKILL.md` to add a Secret, change a key,
read a value or rotate a credential. It holds the commands; the rules above
and below hold whatever the task.

## Enforcement Layers

Four layers, because each catches what the others cannot:

| Layer | Runs | Blocks on | Bypass |
|---|---|---|---|
| pre-commit git hook | `git commit`, changed files | secrets | `--no-verify` |
| pre-push git hook | `git push`, whole tree | secrets | `--no-verify` |
| GitHub Actions | push and PR | secrets, kustomize, inventory | none |
| Claude `pre-git.sh` guard | agent runs `git commit`/`git push` | secrets | n/a |

Drift reporting is advisory at every layer and never blocks.

Hooks are per-clone state. `just hooks-check` (also part of `just validate-local`)
asserts they are installed, because on at least one clone they were not and every
scan silently depended on someone typing `just check`.

## Pre-commit Hooks

The following hooks protect against secret leakage:
- `detect-private-key` - Catches PEM/SSH keys
- `gitleaks` - Comprehensive secret scanning
- `detect-secrets` - Pattern-based detection
- `forbid-sops-age-secret` - Blocks sops-age-secret.yaml
- `forbid-plain-age-keys` - Blocks age key files
- `check-sops-encryption` - Verifies `.enc.yaml` files are encrypted
- `check-plaintext-secrets` - Verifies **any** `kind: Secret` is encrypted,
  regardless of filename

The last two are not redundant. `check-sops-encryption` starts from the
filename, so it only ever polices files someone already meant to encrypt; a
Secret committed as a plain `secret.yaml` is invisible to it. That is exactly
how a live Qdrant API key and a Neo4j password reached this repository.
`check-plaintext-secrets` starts from `kind: Secret` in parsed YAML instead.

## Patterns to Watch For

When writing YAML files in `infrastructure/gitops/`:
- NEVER write values that look like passwords, tokens, API keys, or connection strings
- If a value contains credentials, it MUST go in a SOPS-encrypted secret
- Connection strings with passwords (e.g., `postgresql://user:pass@host`) are ALWAYS secrets  # pragma: allowlist secret
- Base64-encoded data in Kubernetes secrets MUST use SOPS encryption

Common secret locations:
- `infrastructure/gitops/apps/*/secret*.yaml` — Must be `.enc.yaml`
- `config/local.yaml` — Gitignored, but never commit credentials even here
- `.env` files — Gitignored, credentials belong here for local dev only

## If a Secret Is Exposed

Stop, do not push, do not repeat the value, and tell the operator. Then
follow `.agents/skills/secret-leak-response/SKILL.md`. Revoking or rotating
the credential is the fix; cleaning the history is not.
