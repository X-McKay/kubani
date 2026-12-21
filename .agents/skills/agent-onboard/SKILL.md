---
name: agent-onboard
description: Use when adding a new agent to the agent platform - registering an agent from its source repository with a tenant (just agent register), onboarding the first agent of a new agent repository, or checking a new agent's source against this repository before its first release (just agent-preflight). Covers the repository prerequisites, the registration, marking a test fixture, the offline preflight and the one pull request, and ends with the Agent applied by Flux and waiting for its first release.
---

# Agent onboard

Registering an agent copies its `deploy/agent.yaml` from the source
repository into this one, byte for byte, and derives from it who may sign
the agent's releases. The copy is what Flux applies and what review approves,
so it is written by `just agent register` and never by hand.

## When to use

- A new agent is merged in its source repository and has never run here.
- The first agent of a new agent repository.

Something else applies when:

- The agent is already registered and gets a new version, or its
  `deploy/agent.yaml` changed: procedure 2 in
  `docs/infrastructure/configuration/agent-operations.md`.
- The tenant does not exist yet: "Adding a tenant" in the same guide, first.
- An agent is being switched off: "Retiring an agent the pull request path
  owns" in the same guide.

## Before you start

- **The platform's state.** `just agent state`, then `just agent ls --all`.
  The agent's name must not be in the list: names are unique across tenants.
- **The agent's source is merged** on the default branch of its repository,
  as `agents/<agent>/` with `deploy/agent.yaml` naming the agent and the
  tenant's namespace.
- **A clean clone of that repository at the merged commit**, with its
  environment built. Make a fresh clone instead of using a checkout someone
  is working in:

  ```bash
  git clone https://github.com/<owner>/<repo>.git <clone> && (cd <clone> && uv sync --locked)
  export KUBANI_AGENT_SOURCE=<clone>
  ```

- **The repository can publish releases.** It needs the secrets
  `REGISTRY_USERNAME` and `REGISTRY_PASSWORD` and the variable
  `RELEASE_RUNNER`. These list the names without any value:

  ```bash
  gh secret list -R <owner>/<repo> --json name --jq '[.[].name]'
  gh variable list -R <owner>/<repo> --json name --jq '[.[].name]'
  ```

  Setting them is the operator's step. Registration does not need them; the
  first release does.
- **Fixture or for use.** An agent that exists to test the platform is a
  fixture. Anything else is meant for use.

## Steps

1. Register the agent with its tenant:

   ```bash
   just agent register <tenant> <owner>/<repo> <agent>
   ```

   It prints one JSON document. With `"ok": true` it lists what it wrote
   under `files`: the agent's directory, the agents kustomization, the
   tenant's signer pin in both places it is declared, and the registry feed.
   Read [references/register.md](references/register.md) when it refuses, or
   to see what each file is for.

2. For a fixture only, add the label patch to the agent's new
   `kustomization.yaml`, above `resources:`. The block is in the same
   reference.

3. Record the agent's purpose in `tests/test_agent_ops.py`: add its name to
   `FIXTURES`, or to the list of agents meant for use in the test below it.
   The test fails until one of the two holds the name. For an agent meant
   for use, also add its name to the sentence that lists them under "Test
   fixtures and agents meant for use" in
   `docs/infrastructure/configuration/agent-operations.md`.

4. Check the source against this repository, with the tag the first release
   will carry:

   ```bash
   just agent-preflight <agent> --tag <agent>/v0.1.0
   ```

   It is offline and writes nothing. Every required check must be `pass`.
   It compares the source with the copy step 1 wrote, so it fails
   `agent_semantics` if it is run before the registration.

5. Preview and check: run the preview of `gitops-change`, its step 4, for
   each Kustomization below, then `change-preflight`. The change spans
   three Flux Kustomizations, and the preview of each shows one thing:

   | Kustomization | Shows |
   |---|---|
   | `infrastructure` | The signer pin, on the tenant Namespace and in the `tenant-signers` ConfigMap |
   | `apps` | `Agent/<tenant>/<agent> created` |
   | `agent-platform-workloads` | The `agent-registry-feed` ConfigMap |

6. Commit exactly the files from `files`, plus the edits of steps 2 and 3,
   as one pull request. Put the Agent's capabilities in its description:
   owner, identity mode, model grants and budgets, tools, runtime. That file
   is what the review approves.

## Verify

After the pull request is merged and Flux has applied it:

- The Agent is enabled and ready:

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get agent <agent> -n <tenant> \
    -o jsonpath='{range .status.conditions[*]}{.type}={.status}({.reason}) {end}'
  ```

  prints `Enabled=True(Enabled) Ready=True(Ready)`.
- `just agent ls --all` lists it with no runnable release.
- `just agent check-sync` reports every agent `ok`.

No session can run yet. That needs a staged and approved release.

## Approval points

- Setting the repository's secrets and its variable. Hand those commands to
  the operator. In Claude Code the pre-bash hook refuses them as well.
- Opening and merging the pull request.
- An Agent that asks for more than the review expects: a new model backend,
  a tool with an effect other than `remote_read`, on-behalf-of identity. Say
  so in the pull request; do not register it quietly.
- A new tenant, or an agent moved to another tenant.

## Hand off

- With the Agent applied: the first release, which is steps 3 to 5 of
  procedure 1 in `docs/infrastructure/configuration/agent-operations.md`
  (push the tag, `just agent stage`, `just agent approve`).
- If Flux does not apply the pull request: `troubleshoot`.
- To confirm the platform afterwards: `cluster-health`, and `just agent state`.

## Gotchas

- `register` records the clone's current commit and does not check that the
  commit is on the default branch or pushed. A working checkout can register
  a commit nobody else has, which is why this skill starts from a fresh clone.
- A refusal writes nothing, and a failure to render the registry feed
  restores every file. If `git status` shows a partial change, something
  else wrote it.
- A budget below what the policy service reserves for each call is refused
  (131072 tokens for `llm-main`, 32768 for `llm-fast`). The fix is in the
  agent's source; never raise a budget or edit the copy here to get past it.
- The signer pin is derived from the headers of the tenant's committed
  Agents. A hand edit to either copy fails `just agent check-sync`.
- `just agent ls` leaves fixtures out, so a new fixture seems to be missing.
  Use `ls --all`.
- The preflight needs the clone's own `.venv`. Without it
  `source_compatibility` is `unavailable` and the command exits 1.
- The preflight refuses a tag that already exists in the clone.
- A new agent runs with its own identity unless its Agent says on-behalf-of.
  One that requires delegation needs a signed-in person to consent at its
  first session, which automation never does.
