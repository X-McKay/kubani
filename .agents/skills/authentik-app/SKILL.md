---
name: authentik-app
description: Use when putting Authentik sign-in in front of a browser-facing service - Traefik forwardAuth for a UI with no login of its own, or native OIDC for an app that supports it - and when editing an Authentik blueprint, limiting an application to a group, or removing an application. Covers the blueprint entries, the outpost's provider list, the Middleware and Ingress annotation, the client secret, the order to merge in, and how to confirm Authentik applied the change.
---

# Authentik app

An application exists in Authentik because a blueprint in git declares it.
Authentik reads the blueprint by itself, minutes to an hour after the merge,
and reports a mistake only in its own database. So the work is the blueprint
entries, a check before the merge, and a look at Authentik after it.

## When to use

- A browser UI needs sign-in: forwardAuth, or native OIDC.
- A blueprint entry is added, changed or removed.
- An application is limited to a group.

Something else applies when:

- The client is an agent or a service calling a model through the AI
  gateway: `gateway-onboard`.
- The surface is not HTTP (Postgres, Redis, RESP on FalkorDB). Authentik
  cannot protect it; it keeps its own credential, which is `sops-secret`.
- The task is the Authentik version or an upgrade:
  `docs/infrastructure/operations/authentik-upgrade.md`.
- The identity provider is Keycloak at `idp.almckay.io`. That is the agent
  platform's, and no skill covers it yet.

## Before you start

- **The row.** The decision table in `.claude/rules/auth.md` picks the
  mechanism. Native OIDC when the app supports it well; forwardAuth for a UI
  with no login of its own. Grafana, Temporal and OpenShell use native OIDC.
- **What Authentik holds now**, which is not always what git says:

  ```bash
  just authentik-status
  ```

  An application listed there and absent from
  `infrastructure/gitops/apps/authentik/blueprints-configmap.yaml` was made
  by hand in the admin UI. Put it in a blueprint before changing it.
- **The names**: the hostname, the service's namespace, and a slug. The slug
  is in the issuer URL and is hard to change later.
- **For native OIDC**: the app's exact redirect URI, and whether the app can
  keep a secret (confidential client) or runs where it cannot (public client
  with PKCE).

## Steps

1. Add the entries to the blueprint ConfigMap. The shapes to copy, entry by
   entry, are in
   [references/blueprint-entries.md](references/blueprint-entries.md).
   - forwardAuth: a proxy provider and an application in
     `kubani-forward-auth.yaml`, and the provider's id in the outpost entry's
     `providers` list in the same file.
   - Native OIDC: an OAuth2 provider and an application in a blueprint file
     of their own, `kubani-<slug>.yaml`. (Grafana's sit in
     `kubani-forward-auth.yaml`, from before that was the practice.)

2. forwardAuth only: the route.
   - The service's namespace needs a Middleware named `authentik-auth`. If it
     has none, copy `infrastructure/gitops/apps/monitoring/middleware.yaml`,
     change the namespace and list the copy in the service's kustomization.
   - Put the annotation on the Ingress:

     ```yaml
     traefik.ingress.kubernetes.io/router.middlewares: <namespace>-authentik-auth@kubernetescrd
     ```

3. Native OIDC only: the client.
   - Confidential: the client id and secret go in an encrypted Secret in
     `auth` and in the app's namespace, with the same values. `sops-secret`
     has the steps, under "The same value in a second file". Authentik reads them from its environment, so add both
     to `global.env` in `infrastructure/gitops/apps/authentik/helmrelease.yaml`.
   - Public: the client id is a fixed readable value in the blueprint and in
     the app's configuration. There is no secret.
   - Point the app at the issuer `https://auth.almckay.io/application/o/<slug>/`.
   - If the app's namespace limits egress, add a rule to Traefik in
     `kube-system`, as `infrastructure/gitops/apps/openshell/netpol.yaml`
     has: inside the cluster every `*.almckay.io` name resolves to the
     Traefik Service.

4. Check the blueprint before anything else looks at it:

   ```bash
   just test tests/test_authentik_blueprints.py
   ```

5. Choose the order.
   - A service nobody uses yet: one pull request with everything.
   - forwardAuth in front of a service people already use: two. The
     blueprint first; the annotation after step 7 has passed. An annotation
     that arrives first answers every request with a 404 until Authentik has
     applied the blueprint.

6. Record it: the service's `auth.md`, and a row for the hostname in the
   auth inventory in
   `docs/infrastructure/configuration/authentik-app-access.md`.

7. Follow `gitops-change` from its preview step. The owning Flux
   Kustomization is `apps` for the blueprint. An Ingress under
   `infrastructure/gitops/infrastructure/` belongs to `infrastructure`.
   For a service that is itself new, go back to `new-service` here: its
   last step takes both to `gitops-change` as one pull request.

8. After Flux has applied the merge, wait for Authentik, then run
   `just authentik-status` and read the three things in Verify. Nothing has
   to be reconciled or restarted for a blueprint.

## Verify

`just authentik-status` shows:

- The blueprint `successful`, with a last-applied time later than the merge.
  Times are UTC. A status of `error` means Authentik rejected the file and
  kept what it had.
- The application, with the provider type expected.
- For forwardAuth, the provider under the embedded outpost.

Then, without a session:

```bash
curl -sk -o /dev/null -w '%{http_code} %{redirect_url}\n' https://<host>/
```

- forwardAuth answers `302` to `https://auth.almckay.io/application/o/authorize/`.
  A `404` means the outpost does not serve the host.
- Native OIDC: the issuer's discovery document answers `200`, and the app's
  own login redirects to Authentik.

  ```bash
  curl -sk -o /dev/null -w '%{http_code}\n' https://auth.almckay.io/application/o/<slug>/.well-known/openid-configuration
  ```

None of this signs in. A person completes one sign-in and says so in the
pull request or after it.

## Approval points

- Anything that restarts Authentik: a change to its HelmRelease values,
  including the environment variables of step 3. Sign-in is down for every
  application while it restarts.
- Limiting or widening who can sign in: a group, a policy binding, a member.
- A user or service account declared in a blueprint.
- An entry set to `state: absent`, and the later removal of the entry.
- Applying a blueprint by hand in the worker when Authentik has not picked
  it up. The operator runs it.
- Opening and merging the pull request.

## Hand off

- For the client's credentials: `sops-secret`.
- With the manifests ready: `gitops-change`, from its preview step.
- After the merge: `cluster-health`. If sign-in fails: `troubleshoot`.
- For a new service that brought you here: back to `new-service` after
  step 6, at its step that lists the directory. It opens the one pull
  request.

## Gotchas

- An application with no policy binding admits every Authentik user. The
  three forwardAuth applications have none.
- The outpost's `providers` list is the whole list. A provider left out of
  it is taken off the outpost.
- `!KeyOf` resolves only inside one blueprint file, so every proxy provider
  is in the file that holds the outpost entry.
- An OAuth2 provider created by blueprint with no `grant_types` gets an
  empty list, and every authorize call answers `invalid_request`.
- Removing a blueprint file removes nothing from Authentik. Set the entries
  to `state: absent` first; the reference has the order.
- A change made in the admin UI to an object a blueprint declares is
  overwritten the next time the blueprint is applied.
- A Middleware is namespaced, and the annotation's prefix is the namespace
  that holds it. Each namespace that uses forwardAuth keeps its own copy.
- forwardAuth covers the browser path through Traefik. It does not replace
  the service's own credential: Qdrant keeps its API key and FalkorDB its
  password.
- Authentik applies a changed file when it notices it and otherwise at its
  hourly discovery. Observed here: three minutes after one commit, about an
  hour after another.
- Reconciling the Authentik HelmRelease does nothing for a blueprint. The
  blueprint is a ConfigMap that the `apps` Kustomization applies and the
  worker reads from its mount.
