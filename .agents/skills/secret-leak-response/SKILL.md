---
name: secret-leak-response
description: Use when a password, token, API key or private key is found in plaintext where it should not be (a commit, a pushed branch, a pull request, an issue, a CI log, a pod log, a document or the conversation), when a scanner or a GitHub secret-scanning alert reports a value that is already committed, when the age key has been displayed or copied, or when someone says a credential leaked or was exposed. The operator leads this. Covers what to stop doing at once, reporting it without repeating the value, how far it reached, making the credential useless before anything else, what to clean up afterwards, and closing the gap that let it through.
---

# Secret leak response

A credential seen where it should not be is treated as known to everyone who
could read that place. Revoking or rotating it is the fix. Removing the text
comes second and never replaces the rotation. The operator leads; an agent
stops, reports, and prepares what it is allowed to.

## When to use

- A value is in plaintext in a commit, a branch, a pull request, an issue, a
  comment, a CI log, a pod log or a document.
- A command printed a value into the conversation.
- gitleaks, detect-secrets, `just secrets-check` or GitHub secret scanning
  reports a value that is already in a commit.
- The alert `AgentPlatformTokenInLogs` fires.
- The age key was displayed, copied or committed.

Something else applies when:

- A hook refused the commit and the value has never been in one. Nothing has
  leaked: encrypt it with `sops-secret` and commit again.
- The credential is being rotated on schedule: `sops-secret`.

## Before you start

- **Do not repeat the value.** Name it by file, line, commit, Secret and key.
  Do not quote the line, and do not run a command that prints it again
  (see Gotchas).
- **Do not use the value.** Decline test logins. Tell the operator where
  the exposure occurred without repeating the value. Only after rotation
  may the operator check that the old credential is refused.
- **Do not push, and do not open or update a pull request** from a branch
  that holds it.
- **Do not hide it first.** Amending, deleting the branch or pushing over it
  does not remove a pushed value, and it delays the fix.

## Steps

1. **Stop and tell the operator.** Say where it is (path and line, commit,
   URL, or "in this conversation"), which credential it is by name, and
   whether you have displayed it. Send this before the rest is known.

2. **Find how far it reached.** None of these print the value:

   ```bash
   git log --all --oneline -- <path>                           # commits that hold the file
   gh api "repos/{owner}/{repo}/commits/<commit>" --jq .sha    # does GitHub have the commit?
   gh pr list --state all --search <commit> --json number,state,title
   gh repo view --json visibility --jq .visibility
   git grep -n '<secret name>' infrastructure/gitops           # what uses it
   ```

   The second command decides whether a commit was pushed. Run it for each
   commit the first one lists.

   | It prints | Meaning |
   |---|---|
   | The commit's id | GitHub has it. It was pushed, and deleting its branch since has not removed it |
   | `No commit found for SHA` | GitHub does not have it |
   | Anything else (no network, not signed in) | Not known. Treat it as pushed |

   Do not use `git branch -r --contains` for this. It reads this clone's
   record of the remote's branches, and prints nothing for a commit whose
   branch was merged and deleted, which GitHub still serves to anyone who
   has the id.

   | Where it was | Who could read it | Rotate |
   |---|---|---|
   | The working tree, or a commit made in this checkout that GitHub does not have | This machine | The operator decides |
   | The conversation or a command's output | The session transcript on this machine and the service that runs the model | The operator decides |
   | A commit GitHub has, on a branch or not, or a pull request, issue, comment or Actions log | Anyone. The repository is public | Yes, now |
   | A commit whose history is not known: made elsewhere, or old enough that GitHub may have discarded it | Assume anyone | Yes, now |
   | A pod log | Anyone who can query Loki, for seven days | Yes, unless the token has already expired |

   Treat the value as the live one unless the operator knows otherwise.

3. **Make it useless.** The kind of credential decides the first action:

   | Kind | First action | Who |
   |---|---|---|
   | Issued by an outside provider (Cloudflare, GitHub, Hugging Face, the NAS) | Revoke it at the provider now. It works from the internet, so it does not wait for a pull request | Operator |
   | Used only inside the cluster | Rotate it with `sops-secret` and its rotation reference, in a pull request opened now | Agent prepares a generated value; operator merges |
   | A short-lived token in a log | Nothing once its lifetime has passed. Find what logged it | Agent |
   | The age key | Rotate the key, then every credential in the repository | Operator |

   A value stored in more than one file is rotated in all of them; the
   rotation reference lists the pairs.

   The age key is the worst case. With it and the public repository, every
   value ever committed can be read, old commits included, so re-encrypting
   under a new key is not enough. The key rotation is "Rotating Age
   Encryption Keys" in `docs/infrastructure/configuration/secrets.md`.

4. **Take the plaintext out of the tree** in the same pull request as the
   rotation: replace the file with an encrypted one, or delete the line.
   Write the commit and the pull request without the value and without
   quoting the line.

   If the value is only in your newest commit, you made that commit in this
   checkout, and step 2 printed `No commit found for SHA` for it, undo the
   commit instead and commit again without the file:

   ```bash
   git reset --soft HEAD~1
   git restore --staged <path>
   ```

   An older commit that GitHub does not have is the operator's to rewrite.

5. **Clean up what else holds it.** All of these are the operator's:

   - A comment, issue or pull request body: edit it, then delete the earlier
     revision from its edit history.
   - An Actions log: delete the run.
   - A GitHub secret-scanning alert: close it as revoked.
   - The session transcript, if the value was printed in a conversation.
   - Git history: leave it. Once the credential is revoked the old value is
     harmless, which is also GitHub's guidance. The Qdrant key found on
     2026-08-09 was rotated and its history left alone. Rewriting is for
     something that cannot be revoked, and it costs a bypass of the ruleset
     on `main`, new hashes for every later commit, a rebase or a fresh
     checkout for every open pull request and every worktree, and a request
     to GitHub Support, because the old commits stay readable on GitHub until
     Support removes them.

6. **Close the gap.** Find the layer that should have stopped it and why it
   did not:

   | Cause | Check | Fix |
   |---|---|---|
   | The git hooks are not installed in the clone | `just hooks-check` | `uv run pre-commit install` |
   | Committed with `--no-verify` | Nothing records it; ask whoever made the commit | Do not bypass; a failing hook is fixed, not skipped |
   | Not a `kind: Secret` under `infrastructure/gitops/` (a document, a script, an env file) | Only gitleaks and detect-secrets look there, by pattern, on staged changes | A pattern in `.gitleaks.toml`, or move the value into a Secret |
   | The path or line is exempt | `.gitleaks.toml`, `.gitleaksignore`, `.secrets.baseline`, a `pragma: allowlist secret` comment, anything under `tests/` | Remove the exemption |
   | A command printed it | No scanner sees command output | Use `just secret-value`, which compares and copies without printing |

   Add a test or a hook that fails on a made-up value in the same place, and
   take the change through `change-preflight`.

## Verify

- The old credential is refused and the new one is accepted, by the checks
  in `sops-secret`.
- `just secrets-check` exits 0 and the tree holds no plaintext.
- No open secret-scanning alert:

  ```bash
  gh api 'repos/{owner}/{repo}/secret-scanning/alerts?hide_secret=true&state=open' --jq length
  ```

- The gap in step 6 is closed and a test proves it.
- The operator has the list of what still holds the old value (history,
  logs, transcripts) and has decided about each.

## Approval points

Everything except reporting, the read-only commands in step 2, preparing a
rotation of a generated value, and the fix in step 6. In particular:

- Revoking or reissuing anything at a provider.
- Whether to rotate a value that never left this machine.
- Merging the rotation, and any rotation in `vllm`, which restarts an engine.
- Rewriting history, a forced push, bypassing the ruleset on `main`.
- Deleting comments, pull requests, runs or transcripts, and writing to
  GitHub Support.
- Anything to do with the age key.
- Adding an entry to `.gitleaksignore` or `.secrets.baseline`, or an
  allowlist comment, to make a finding go away.

## Hand off

- To rotate: `sops-secret`, starting at "Rotate a credential". It hands on
  to `gitops-change`.
- For the hook or test that closes the gap: `change-preflight`.
- After the new value is live: `cluster-health`.

## Gotchas

- A new commit that deletes the file leaves the value in the earlier commit.
  Deleting the branch or pushing over it leaves the commit readable on GitHub
  by its hash and through the pull request's refs.
- These print the value again: `git show`, `git diff` and `git log -p` on the
  file, `cat`, and gitleaks without `--redact`. Use the commands in step 2.
- A public commit message, pull request title or issue that says where a
  live value sits points at it. Revoke first, describe afterwards.
- GitHub push protection and secret scanning recognise provider token
  formats only. A database password or a generated key passes both.
- The gitleaks and detect-secrets hooks read staged changes only. CI runs
  the Kubernetes Secret checks and neither of those two, and nothing scans
  history.
- A plaintext Secret that reached `main` has been applied by Flux. The live
  value in the cluster is the leaked one until the rotation merges.
- A leaked default is still a leak. The Qdrant key held the word "changeme"
  and was the working credential.
