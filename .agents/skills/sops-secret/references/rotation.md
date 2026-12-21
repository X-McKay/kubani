# Rotating a credential

Read this before changing the value of a credential that something already
uses. Changing the encrypted file is the small part; the kind of credential
decides the rest.

## What kind of credential it is

| Kind | Examples here | Beyond the file |
|---|---|---|
| A service reads it from its environment and checks callers against it | Qdrant API keys, the Redis password, FalkorDB passwords, the vLLM API keys, the broker admin token | Nothing has to be issued by anyone else: generate, set, merge, and the service and every client restart |
| A data store holds it itself | PostgreSQL role passwords, the Authentik, Keycloak and Grafana bootstrap admins, the Trillian MySQL passwords | The store set it at first start. A new Secret changes nothing in the store, and clients then present a password it refuses. The password is changed in the store as well. Operator. One exception: the `agent_registry` role is set from its Secret by the init Job in `infrastructure/gitops/apps/agent-platform/registry-db-init-job.yaml` each time the Job runs |
| An outside provider issues it | The Cloudflare API token, the GitHub App key and tokens, the Hugging Face token, the NAS credentials | The operator issues the new one at the provider and stages the file, and revokes the old one there after the new one is verified |
| An identity provider issues it to a client | OIDC client secrets for Grafana, Temporal, the gateway and the agent platform | Changed at the provider and in the client's file, together. For Authentik the provider side is the Secret in `auth` that the blueprint reads, and changing it restarts Authentik: ask first. For any other provider it is the operator's |
| Derived from another value | The registry `users` file and pull secrets, the ntfy users and tokens | Minted by a script the operator runs. `docs/infrastructure/operations/pending-secrets.md` has the ntfy and Qdrant procedure |
| A key that protects data, sessions or signatures | `secret-key` in the Authentik Secret, the vault and session payload keys of the agent platform, the Sigstore keys | Not a rotation. What the old key encrypted or signed stops being readable or verifiable. It needs its own plan with the operator |

## The same value in more than one file

A Secret cannot be read across namespaces, so a shared credential is stored
once per namespace. Every copy changes in the same commit. Known copies:

| Credential | Files |
|---|---|
| Redis password | `infrastructure/gitops/apps/redis/secret.enc.yaml`, and `redis-password` in `infrastructure/gitops/apps/authentik/secret.enc.yaml` |
| Authentik's PostgreSQL password | `password` in `infrastructure/gitops/apps/postgresql/secret.enc.yaml`, and `postgres-password` in `infrastructure/gitops/apps/authentik/secret.enc.yaml` |
| Qdrant read-only key | `infrastructure/gitops/infrastructure/qdrant/readonly-secret.enc.yaml`, `infrastructure/gitops/apps/monitoring/qdrant-metrics.enc.yaml` |
| Grafana OIDC client | `infrastructure/gitops/apps/monitoring/oauth-secret.enc.yaml`, `infrastructure/gitops/apps/authentik/grafana-oidc-client.enc.yaml` |
| FalkorDB user for Graphiti | `infrastructure/gitops/infrastructure/falkordb/graphiti-mcp-user.enc.yaml`, `infrastructure/gitops/apps/mcp/graphiti-mcp.enc.yaml` |
| Agent registry database role | `infrastructure/gitops/apps/agent-platform/agent-registry-db.enc.yaml`, `infrastructure/gitops/apps/agent-platform/agent-registry-db-database.enc.yaml` |
| Agent platform OIDC clients | each `idp-client-*.enc.yaml`, and the matching key in `infrastructure/gitops/apps/keycloak/keycloak-client-secrets.enc.yaml` |
| Cloudflare API token | `infrastructure/gitops/infrastructure/cert-manager/cloudflare-secret.enc.yaml`, `infrastructure/gitops/infrastructure/external-dns/secret.enc.yaml` |
| PostgreSQL MCP roles | each `infrastructure/gitops/apps/mcp/postgres-*-role.enc.yaml`, and inside the `DATABASE_URI` of the matching `infrastructure/gitops/apps/mcp/postgres-*.enc.yaml` |
| vLLM API keys | `infrastructure/gitops/apps/vllm/llm-api-key.enc.yaml`, and inside `Authorization` of `infrastructure/gitops/apps/ai-gateway/agents/backend-cred-llm-*.enc.yaml` |

The list is not a guarantee. Search for the Secret's name and read the
comments in the manifests that use it. To confirm two files hold the same
value before and after, use the comparison in
the skill's read-a-value reference, with the second file in place of the
cluster. A value embedded in a longer string, such as a connection string
or an `Authorization` header, is rebuilt in the staged file, not set as one
key.

## Sequence

1. Generate the new value: letters and digits, 40 characters, never
   displayed. The command is in the skill, under "Change or add one key".
2. Set it in every file that holds it. One commit.
3. Take the commit through the gitops-change skill: preview, pull request,
   merge, reconcile.
4. Confirm the cluster has the new Secret, with the comparison in the
   skill's read-a-value reference.
5. Restart what reads it (next section).
6. Verify: the new credential is accepted, and the old one is refused. The
   old value is still in git, encrypted, in the commit before the rotation:
   `git show <commit>:<file>` into a file outside the repository, then
   extract from that file into the same check.
7. For an OIDC client secret, put the date in the "Last
   rotated" column of the auth inventory in
   `docs/infrastructure/configuration/authentik-app-access.md`.

## What restarts

| Workload | On a Secret change |
|---|---|
| Anything with the `reloader.stakater.com/auto` annotation | Restarts by itself once Flux has applied the Secret |
| Every Deployment in `vllm` (the three engines and both brokers) | Has the annotation. Rotating a Secret there restarts an engine. Ask first |
| PostgreSQL, Redis, Qdrant, FalkorDB | No annotation. The pod is replaced by hand, and in those namespaces that is the operator's command |
| A Job or CronJob | Reads the value the next time it runs |

Never `kubectl rollout restart`. A pod is replaced by deleting it, and the
workload brings up a new one.

## Expect a gap

No service here accepts two values of one credential at once. Between the
server restarting with the new value and each client restarting with it,
that client is refused. Put the server and its clients in one commit, say in
the pull request what will be briefly unavailable, and for a shared store
(Redis, PostgreSQL) agree the moment with the operator.

The PostgreSQL admin password also encrypts the nightly backups. Before
rotating it, read the Gotchas of `.agents/skills/postgres-restore/SKILL.md`.

## After an exposure

Once the leak response says to rotate, rotate at once; do not wait for
anything to be cleaned up. An exposed value
stays exposed in every clone, so the rotation is what ends the risk. The
secret-leak-response skill decides who does what first, what is cleaned up
afterwards, and how the gap that let it through is closed.
