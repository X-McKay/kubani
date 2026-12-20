# Reading a value

Read this before running any command that decrypts a value, and to compare
an encrypted file with the cluster.

The rule: a decrypted value goes from SOPS straight into the program that
needs it. It is not printed, not written to a file in the repository, and
not put in a URL, a commit message, a pull request, a document or evidence.

For an agent this is stricter than for a person. Everything a command prints
becomes part of the session transcript, which is stored outside the cluster.
An agent therefore never runs a command whose output is a value. When the
operator needs to see one, they run the command in their own terminal.

## First, check whether the value is needed

| Question | Answer without a value |
|---|---|
| Which keys does the Secret have? | Read the `.enc.yaml`; key names are not encrypted |
| Is the file intact? | `SOPS_AGE_KEY_FILE="$KEY" sops -d <file> > /dev/null && echo decrypts` |
| Did Flux apply this version? | The comparison below |
| Do two files hold the same value? | The comparison below, with a second file in place of the cluster |
| Is the pod using it? | The pod started after Flux applied the change: compare the pod's age with the Kustomization's last applied time |

## Compare a file with the cluster

Prints one word. Both sides are hashed inside the command and neither is
shown:

```bash
[ "$(SOPS_AGE_KEY_FILE="$KEY" sops -d --extract '["stringData"]["<key>"]' <file> | sha256sum)" = \
  "$(KUBECONFIG=/home/al/.kube/config kubectl get secret <name> -n <namespace> -o jsonpath='{.data.<key>}' | base64 -d | sha256sum)" ] \
  && echo match || echo differ
```

- `KEY` is set as in the skill's "Before you start".
- The file side is `["stringData"]["<key>"]`, or `["data"]["<key>"]` for the
  one file that uses `data`, where the value is base64 and the cluster side
  drops `| base64 -d`.
- A key with a dot in its name is escaped in the jsonpath:
  `{.data.config\.yml}`.
- `differ` straight after a merge usually means Flux has not reconciled
  yet. Check the Kustomization's revision before anything else.

## Give a value to a program

Extract one key, into a pipe or into the environment of one command:

```bash
SOPS_AGE_KEY_FILE="$KEY" sops -d --extract '["stringData"]["<key>"]' <file> | <program that reads it from stdin>
```

```bash
TOKEN="$(SOPS_AGE_KEY_FILE="$KEY" sops -d --extract '["stringData"]["<key>"]' <file>)" <program that reads TOKEN>
```

- Extract one key. Do not decrypt the whole file to pick one out.
- Do not pass a value as a command-line argument when the program accepts
  it another way; arguments are visible to every process on the host.
- Do not run the program with tracing or verbose output that echoes headers
  or the environment (`set -x`, `curl -v`).
- Prefer a check that runs inside the cluster, where the pod already has
  the value, over bringing the value to the workstation.

## For the operator

To see a value, in your own terminal, from the main checkout:

```bash
SOPS_AGE_KEY_FILE=age.key sops -d --extract '["stringData"]["<key>"]' <file>
```

To change one by hand, `SOPS_AGE_KEY_FILE=age.key sops <file>` opens the
decrypted file in `$EDITOR` and encrypts it again on save.
