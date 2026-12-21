# Platform components

Read the entry for the component being changed, before the change record
is written.

| Component | Manifest | Can it go back? |
|---|---|---|
| Authentik | `infrastructure/gitops/apps/authentik/helmrelease.yaml` | No, once a migration has run |
| PostgreSQL | `infrastructure/gitops/apps/postgresql/helmrelease.yaml` | A minor: yes. A major: no |
| Longhorn | `infrastructure/gitops/infrastructure/longhorn/helmrelease.yaml` | No |
| agentgateway | `infrastructure/gitops/apps/ai-gateway/helmrelease.yaml` | Yes |
| Traefik | `infrastructure/gitops/infrastructure/traefik/traefik-config.yaml` | Yes |
| cert-manager | `infrastructure/gitops/infrastructure/cert-manager/helmrelease.yaml` | Yes, within what its notes allow |
| Kyverno | `infrastructure/gitops/infrastructure/kyverno/helmrelease.yaml` | Yes, within what its notes allow |

## Authentik

- **Three fields move together:** the chart `version`, `global.image.tag`
  and `global.image.digest`. A change to one alone leaves the release
  running a mix.
- **One calendar release at a time,** each at its latest patch before the
  next. A jump across releases is not supported upstream, and the attempt
  in May 2026 is why the upgrade was held for months.
- **No downgrade.** After a migration starts, the way back is a restore of
  the database copy taken before that hop, which has never been rehearsed
  against the live database: see the real-loss reference of
  `postgres-restore`.
- **The release retries a failed upgrade.** The manifest sets
  `upgrade.remediation.retries: 3`, so Flux rolls a failed upgrade back and
  tries again. On a failed migration that is the old version started
  against a changed schema. The 2026 upgrade ran its migrations as separate
  Jobs, one process at a time, with the server and worker at zero replicas.
- **Rehearse first.** Run the hop against a restored copy of the newest
  backup before the live one. The manifests and the record of how it was
  done are `infrastructure/gitops/apps/authentik-upgrade-rehearsal/` and
  `docs/infrastructure/operations/authentik-upgrade.md`.
- **Interrupts:** sign-in for every service behind Authentik, and
  forwardAuth on every Ingress that uses it, for as long as the server is
  down.
- **Check:** `just authentik-status` before and after. Every blueprint is
  `successful`, and the applications, providers and the outpost's provider
  list are the same as before.

## PostgreSQL

- **The image tag is `latest`, pinned by digest.** Bitnami removed version
  tags from docker.io, so the digest is the version. Keep the override on
  the tag.
- **The pgvector overlay is built for that exact image.** The digest and
  the overlay under `infrastructure/gitops/apps/postgresql/pgvector-portable/`
  change in one stage, or the extension does not load.
- **Other manifests pin the same digest** for its client tools. A dump
  tool older than the server refuses to dump it, so the digest in
  `infrastructure/gitops/apps/postgres-backup/cronjob.yaml` moves in the
  same stage as the server's. The restore verifier's moves with the next
  drill: a Job cannot be edited once it exists, and the drill gives it a
  new name. The completed init and role Jobs are left as they are, for the
  same reason.
- **A major version is not a stage of this skill yet.** It rewrites the
  data directory, the chart does not do it for you, and nothing here has
  rehearsed it. Stop and plan it with the operator.
- **Interrupts:** Authentik, Keycloak, Temporal, the agent registry and the
  PostgreSQL MCP servers, for as long as the one pod restarts.
- **Check:** the `postgresql.select_read` line of `just live-service-probes`,
  and the backup that runs the night after still succeeds.

## Longhorn

- **One minor version at a time,** and never back. Longhorn refuses a
  downgrade and supports an upgrade only from the minor before.
- **Every volume has one replica here.** If a replica is damaged during
  the upgrade there is no second one to rebuild from.
- **Interrupts:** read the target version's upgrade notes for whether
  attached volumes are disturbed. If they are, that is every stateful
  workload at once: PostgreSQL, Qdrant, FalkorDB and whatever else holds a
  Longhorn claim.
- **Before:** a fresh PostgreSQL backup, and every volume healthy.
- **Check:** the `longhorn.volumes_healthy` line of
  `just live-service-probes`, and:

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get volumes.longhorn.io -n longhorn-system
  ```

## agentgateway

- **Two releases in one file:** `agentgateway-crds` and `agentgateway`, at
  the same version. The second depends on the first.
- **It does not own the Gateway API CRDs.** Those come from the Traefik CRD
  chart inside K3s. Check that their version is inside the range the target
  gateway version supports; the header of the manifest records the last
  check.
- **Ring 1 is a hostname nothing depends on yet,** when the change adds a
  listener or a route. A version change has no ring 1: there is one gateway.
- **Interrupts:** every model and MCP request, for the length of the
  rollout.
- **Check:** one completion through each model hostname, as in the Verify
  section of `gateway-onboard`.

## Traefik

- **The version is K3s's.** Traefik and its CRDs are charts bundled with
  K3s and change when K3s does: that is `host-provision`.
- **This repository owns the configuration,** a HelmChartConfig that adds
  the TCP entry points for PostgreSQL, Redis, Temporal and FalkorDB.
- **One pod, on asio.** A configuration change restarts it, and every
  Ingress and TCP route is down until it is back.
- **Check:** `just live-service-probes`, whose external checks all pass
  through it.

## cert-manager and Kyverno

- **cert-manager** upgrades its CRDs with the chart
  (`upgrade.crds: CreateReplace`). While it is down nothing is issued or
  renewed, and existing certificates keep working. Check: the
  `cert_manager.certificates_ready` line of `just live-service-probes`.
- **Kyverno's** webhooks fail closed, and are limited to namespaces
  labelled `agentplatform.io/tenant`. While it is down no pod is admitted
  in a tenant namespace, and the rest of the cluster is not affected.
  Widening that selector is a decision of its own, not part of an upgrade.
