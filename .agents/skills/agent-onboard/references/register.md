# What `just agent register` writes, and its refusals

Read this when `register` refuses, when the pull request needs explaining,
or when the agent is a test fixture.

## What it writes

`register` prints one JSON document. `files` is the complete list of what it
changed; `added` and `alreadyRegistered` say what happened to each agent
named.

| File | What it is | Applied by |
|---|---|---|
| `infrastructure/gitops/apps/agents/<tenant>/<agent>/agent.yaml` | The source file's exact bytes behind three comment lines that name the repository, the commit and a sha256 of the body | `apps` |
| `infrastructure/gitops/apps/agents/<tenant>/<agent>/kustomization.yaml` | Lists `agent.yaml`. Releases are appended here later | `apps` |
| `infrastructure/gitops/apps/agents/kustomization.yaml` | One new line for the directory | `apps` |
| `infrastructure/gitops/infrastructure/namespace-policy/agent-platform-namespaces.yaml` | The signer pin as annotations on the tenant Namespace, read by the Registry Controller | `infrastructure` |
| `infrastructure/gitops/infrastructure/kyverno/tenant-signers.yaml` | The same pin, read by Kyverno at admission | `infrastructure` |
| `infrastructure/gitops/apps/agent-platform/workloads/agent-registry-feed.json` | The feed the agent registry reads: pins and trusted repositories | `agent-platform-workloads` |

The pin is one branch per source repository, bound to the names of that
repository's own agents, so a repository can sign releases only for the
agents registered from it. Adding an agent adds its name to that branch in
both copies and in the feed.

Several agents of one repository can be registered in one command by naming
them all. Naming an agent that is already registered changes nothing and
reports it under `alreadyRegistered`.

## Refusals

A refusal prints `refused: <message>` and a document with `"ok": false` and
`error.code`, exits 2, and writes nothing.

| Code and message | Cause | Fix |
|---|---|---|
| `invalid-arguments`: `no source checkout: pass --source PATH or set ... KUBANI_AGENT_SOURCE` | Neither was given | Export the variable or pass the flag |
| `conflict`: `<path> is a checkout of <found>, but <agent> is synced from <repo>` | The clone's `origin` is not the repository named in the command | Name the right repository, or pass its clone |
| `conflict`: `<path>/agents/<agent> has uncommitted changes; commit them first` | The clone is not clean | Use a fresh clone of the merged commit |
| `not-found`: `no signer pin for tenant <tenant>` | The tenant is not declared in this repository | Add the tenant first, or correct the name |
| `validation-failed`: `source Agent must be named <agent> in namespace <tenant>` | The source's `metadata` names another agent or another tenant | Change it in the source repository |
| `validation-failed`: `tokensPerSession <n> is below the <m> tokens reserved for each call to <backend>` | The policy service reserves the backend's whole context for each call, so this budget admits none | Raise the budget in the source repository |
| `validation-failed`: `model grant names backend <backend>, which is not in APS_BACKEND_CATALOGUE` | The backend is not one the policy service knows; the message lists those it does | Use a listed backend in the source |
| `validation-failed`: `the registry feed could not be rendered after the change, so nothing was kept` | The feed generator rejected the result | Read the rest of the message; every file was restored |

Every fix that concerns the Agent is made in the source repository, merged
there, and followed by a new clone. The copy here is never edited.

## Marking a test fixture

`agent.yaml` must stay the source's bytes, so the label that marks a fixture
is a patch in the agent's own `kustomization.yaml`. Put it above
`resources:`, because `just agent stage` appends to the list that ends the
file:

```yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
patches:
  - patch: |-
      apiVersion: agentplatform.io/v1alpha1
      kind: Agent
      metadata:
        name: <agent>
        namespace: <tenant>
        labels:
          agentplatform.io/purpose: fixture
resources:
  - agent.yaml
```

The label says what the agent is for and isolates nothing: fixtures share
the tenant's signer pin, runner and policies with every other agent.

## The first agent of a new repository

A repository made with `zetra-agents init` has the same shape as
`X-McKay/zetra-agents`: `agents/<name>/` in one uv workspace, releases
tagged `<agent>/vX.Y.Z`, signed by its own `release.yml`. Registering its
first agent adds a branch for the repository to the tenant's pin. Until the
operator has given the repository the registry credential and the runner
variable, its release workflow cannot publish, and the Agent stays applied
with no release.
