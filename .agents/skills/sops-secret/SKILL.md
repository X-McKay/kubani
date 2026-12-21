---
name: sops-secret
description: Use when adding a Kubernetes Secret, adding or changing a key in an encrypted .enc.yaml file, rotating a password, token or API key, checking that an encrypted file is valid or matches the cluster, or needing a value that lives in a SOPS file. Covers staging plaintext outside the repository, encrypting with SOPS and age, changing one key in place, and what has to restart after a rotation, without a value reaching git, a log or the conversation.
---

# SOPS secret

Every credential is a Kubernetes Secret in a `.enc.yaml` file, encrypted
with SOPS for one age key. Flux decrypts it in the cluster. The encrypted
file is the only stored copy of the value, so it is created, changed and
read through SOPS and never by hand.

## When to use

- Add a Secret.
- Add or change one key in an encrypted file.
- Rotate a credential something already uses.
- Check that a file is encrypted, decrypts, or matches the cluster.
- A task needs a value that lives in an encrypted file.

Something else applies when:

- It is an API key for a client of the AI gateway: read `gateway-onboard`
  first. `just gateway-key <name>` generates and encrypts one, and nothing
  checks it yet.
- A credential is found in plaintext in git, a log, a document or the
  conversation: stop and follow `secret-leak-response`. The operator leads
  that, and it comes back here for the rotation.
- It concerns the age key itself (generate, rotate, back up, install in the
  cluster): the operator's, from "Rotating Age Encryption Keys" in
  `docs/infrastructure/configuration/secrets.md`.

## Before you start

- **Where the value comes from.**

  | Source | Who does what |
  |---|---|
  | Generated here (a password or key nothing else has issued) | You can do every step |
  | Issued by a person or another system (a provider token, an existing password) | The operator stages the file or runs the editor. Do not ask for the value in chat and do not put a pasted value into a command |

- **What reads the Secret.** `git grep -n '<secret name>' infrastructure/gitops`.
  A value used in two namespaces is two files.
- **The repository root as the working directory.** SOPS finds `.sops.yaml`
  from there.
- **The path to the private key.** `age.key` is in the root of the main
  checkout and is not in git, so a worktree does not have it:

  ```bash
  KEY="$(git rev-parse --path-format=absolute --git-common-dir)/../age.key"
  ```

  Encrypting a new file needs only the public key in `.sops.yaml`.
  Decrypting or changing an existing file needs `SOPS_AGE_KEY_FILE="$KEY"`.
  Pass the path; never open, print or copy the file. `just secret-value`
  finds the key the same way and needs nothing set.
- **SOPS 3.11 or newer.** `sops --version`. `just secret-value copy` and
  `generate` give SOPS the value on standard input, which an older SOPS
  cannot take, and they refuse to run on one. Do not work around the refusal
  with `sops set <file> <key> <value>`: an argument is visible to every
  process on the host.

## Steps

### Add a Secret

1. Stage the plaintext outside the repository, in a file named
   `secret.enc.yaml`. Generate the value in the same command so it is never
   displayed. Letters and digits only.

   ```bash
   staged=$(mktemp -d)
   cat > "$staged/secret.enc.yaml" <<EOF
   apiVersion: v1
   kind: Secret
   metadata:
     name: <name>
     namespace: <namespace>
   type: Opaque
   stringData:
     <key>: "$(openssl rand -base64 48 | tr -dc 'a-zA-Z0-9' | head -c 40)"
   EOF
   ```

2. Encrypt it into place and remove the plaintext:

   ```bash
   sops --encrypt "$staged/secret.enc.yaml" > infrastructure/gitops/<path>/<name>.enc.yaml
   shred -u "$staged/secret.enc.yaml" && rmdir "$staged"
   ```

3. Confirm every key holds a value. This prints each key name with `set`,
   and no value:

   ```bash
   just secret-value check infrastructure/gitops/<path>/<name>.enc.yaml
   ```

4. List the file in the `kustomization.yaml` beside it.
5. Reference it from the workload with `secretKeyRef` or `secretRef`, and
   give the workload the `reloader.stakater.com/auto: "true"` annotation.

### Change or add one key

```bash
just secret-value generate <file> <key>
```

It sets the key to 40 random letters and digits, reads it back, and prints
one line without the value. Only that key's line changes in the file. The
operator's alternative for a value they hold is the editor:
`SOPS_AGE_KEY_FILE=age.key sops <file>`.

A Secret's name, namespace, type or labels are changed the same two ways,
never by editing the file's text (see Gotchas).

### The same value in a second file

A value two namespaces need is two files. Make the second with "Add a
Secret", then set its key from the first. The value is not displayed:

```bash
just secret-value copy <first file> <key> <second file> [<second key>]
```

The two keys can have different names. It prints `copied:` once the second
file reads back the same. When the first value cannot be read, or is empty,
it stops with an error and the second file is not touched.

### Rotate a credential

Read [references/rotation.md](references/rotation.md) first. The kind of
credential decides what else has to change, who has to do it, and what
restarts.

### Check a file or use a value

Three checks need no value:

```bash
grep -c 'ENC\[' <file>               # encrypted values present
just secret-value check <file>       # every key decrypts, and none is empty
just secrets-check                   # every Secret in the tree
```

Two comparisons print `match` or `differ` and nothing else:

```bash
just secret-value compare <file> <key> <namespace> <secret name>
just secret-value compare-files <file> <key> <second file> [<second key>]
```

An `ERROR` from either means a value could not be read. That is not a
`differ`, and nothing has been confirmed.

Key names are not encrypted: read them from the file. Read
[references/read-a-value.md](references/read-a-value.md) before running any
other command that decrypts a value.

### Carry it to the cluster

Follow `gitops-change` from its preview step. The preview lists a new
Secret as created. It does not show a changed value in an existing Secret,
so check the file with the commands above.

## Verify

- The file has `sops:` metadata and every value under `stringData` or `data`
  starts with `ENC[`.
- `just secret-value check` lists every key as `set`.
- No plaintext is left: the staged file is gone and `git status` shows only
  `.enc.yaml` and manifest changes.
- `just secrets-check` exits 0.
- After Flux applies it: `just secret-value compare` prints `match` for the
  file and the Secret in the cluster.
- After a rotation: each consumer's pod is newer than the Secret, the new
  credential is accepted and the old one is refused.

## Approval points

- A value issued by a person or another system. The operator enters it.
- Any command whose output is a decrypted value.
- Rotating a credential a data store holds itself, one an outside provider
  issues, or a key that protects data or signatures. The rotation reference
  says which is which.
- Any rotation in `vllm`: every workload there restarts when its Secret
  changes, and that takes an engine down.
- Replacing a pod in a guarded namespace so it reads the new value. Hand the
  operator the command. The guarded namespaces are listed in
  `docs/infrastructure/operations/claude-guards.md`.
- Scripts that mint users or hashes:
  `infrastructure/scripts/ops/make_integration_secrets.sh` and
  `infrastructure/scripts/ops/add_registry_user.sh`. The operator runs them.
- Opening and merging the pull request.

## Hand off

- With the encrypted file ready: `gitops-change`.
- After Flux has applied it and the consumers restarted: `cluster-health`.
- If Flux reports a decryption or MAC error: `troubleshoot`.

## Gotchas

- The creation rule in `.sops.yaml` matches the input file's name. A staged
  file not ending in `.enc.yaml`, or a command run outside the repository
  root, fails with `no matching creation rules found`.
- Editing an encrypted file as text breaks it, even on a line that is not
  encrypted. The file's MAC covers every value, so a renamed Secret or a
  changed namespace fails to decrypt with `MAC mismatch`, here and in Flux.
- `sops --encrypt ... > target` empties the target before SOPS runs. When
  SOPS fails the target is an empty file; never encrypt a file onto itself.
- Only the values under `data` and `stringData` are encrypted. The Secret's
  name, namespace, labels, annotations and key names are readable by anyone
  with the repository.
- A value with shell metacharacters can break its consumer. FalkorDB's
  entrypoint word-splits its arguments, so a password with a space or a
  quote stops the container.
- A new value does not reach a running pod through an env var. The workload
  restarts through the reloader annotation or by its pod being replaced.
  `kubectl rollout restart` is not the way; Flux undoes it.
- The Flux Kustomizations `agent-platform-policies`, `tetragon-policies`
  and `flux-system` do not decrypt. Do not put a `.enc.yaml` under their
  paths.
- All files here but one use `stringData`. The cluster shows the same keys
  under `data`, base64-encoded.
- `just gateway-key` looks for `age.key` in the checkout it runs from, so it
  runs from the main checkout, not a worktree.
- Do not redirect decrypted output into a file inside the repository, and
  do not leave a staged file behind in a temporary directory.
