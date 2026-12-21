# Blueprint entries

Read this when writing or removing entries in
`infrastructure/gitops/apps/authentik/blueprints-configmap.yaml`. Each key of
that ConfigMap is one blueprint file. Every entry below is the shape of one
that is live; copy it and change the names.

## Rules for every entry

| Rule | Why |
|---|---|
| The file's metadata carries a `name` and the label `blueprints.goauthentik.io/instantiate: "true"` | Every file here sets it; with `"false"` Authentik lists the file and does not apply it |
| `identifiers` is what Authentik matches on; `attrs` is what it sets | Changing an identifier creates a second object and leaves the first |
| An entry that another refers to has an `id`, and the reference is `!KeyOf <id>` | It resolves only inside the same file |
| An existing object is looked up with `!Find [<model>, [<field>, <value>]]` | The flows, the signing key and the scope mappings are found this way |
| A secret is `!Env <NAME>`, never a value | The ConfigMap is plaintext in git |
| Authentik applies a file as one transaction | One bad entry rejects the whole file and the status becomes `error` |

## forwardAuth: a UI with no login of its own

In `kubani-forward-auth.yaml`. Three changes: the provider, the application,
and one line in the outpost entry.

```yaml
- id: <slug>-provider
  model: authentik_providers_proxy.proxyprovider
  identifiers:
    name: Kubani <Name>
  attrs:
    authorization_flow: !Find [authentik_flows.flow, [slug, default-provider-authorization-implicit-consent]]
    invalidation_flow: !Find [authentik_flows.flow, [slug, default-provider-invalidation-flow]]
    mode: forward_single
    external_host: https://<host>
    internal_host: http://<service>.<namespace>.svc.cluster.local:<port>
    internal_host_ssl_validation: false

- model: authentik_core.application
  identifiers:
    slug: <slug>
  attrs:
    name: <Name>
    provider: !KeyOf <slug>-provider
    meta_launch_url: https://<host>
    policy_engine_mode: any
```

In the entry for `authentik Embedded Outpost`, add the provider to the list
and keep every line already there:

```yaml
providers:
  - !KeyOf falkordb-provider
  - !KeyOf qdrant-provider
  - !KeyOf prometheus-provider
  - !KeyOf <slug>-provider
```

`external_host` is the exact scheme and hostname of the Ingress. The outpost
matches a request to a provider by it, and answers 404 for a host it does
not know.

## Native OIDC: a confidential client

For an app that runs server-side and can keep a secret. Grafana is the live
example.

```yaml
- id: <slug>-oauth2-provider
  model: authentik_providers_oauth2.oauth2provider
  identifiers:
    name: Kubani <Name>
  attrs:
    authorization_flow: !Find [authentik_flows.flow, [slug, default-provider-authorization-implicit-consent]]
    invalidation_flow: !Find [authentik_flows.flow, [slug, default-provider-invalidation-flow]]
    client_type: confidential
    grant_types:
      - authorization_code
      - refresh_token
    client_id: !Env <NAME>_OAUTH_CLIENT_ID
    client_secret: !Env <NAME>_OAUTH_CLIENT_SECRET
    redirect_uris:
      - matching_mode: strict
        url: https://<host>/<the app's callback path>
    signing_key: !Find [authentik_crypto.certificatekeypair, [name, authentik Self-signed Certificate]]
    property_mappings:
      - !Find [authentik_providers_oauth2.scopemapping, [scope_name, openid]]
      - !Find [authentik_providers_oauth2.scopemapping, [scope_name, email]]
      - !Find [authentik_providers_oauth2.scopemapping, [scope_name, profile]]

- id: <slug>-application
  model: authentik_core.application
  identifiers:
    slug: <slug>
  attrs:
    name: <Name>
    provider: !KeyOf <slug>-oauth2-provider
    meta_launch_url: https://<host>
    policy_engine_mode: any
```

The two `!Env` names are environment variables of the Authentik pods. They
are set under `global.env` in
`infrastructure/gitops/apps/authentik/helmrelease.yaml` from a Secret in
`auth`; `grafana-oidc-client` is the model. The app reads the same two
values from a Secret in its own namespace.

List only the grant types the app uses. Keep `matching_mode: strict` and the
full callback URL.

## Native OIDC: a public client

For a client that cannot keep a secret: a CLI, a browser app, a gateway that
publishes its client id. `kubani-mcp.yaml` and `kubani-openshell.yaml` are
the live examples.

The provider differs from the confidential one in three attributes:

```yaml
client_type: public
client_id: kubani-<slug>
# no client_secret
```

The client id is a fixed readable value, the same in the blueprint and in
the app. It is sent in every authorize URL and is not a credential. The
client uses PKCE in place of a secret.

## Limiting an application to a group

Without a binding every Authentik user can sign in to the application.

```yaml
- id: <slug>-users-group
  model: authentik_core.group
  identifiers:
    name: <slug>-users
  attrs:
    is_superuser: false

- model: authentik_policies.policybinding
  identifiers:
    target: !KeyOf <slug>-application
    group: !KeyOf <slug>-users-group
  attrs:
    order: 0
```

The application entry needs an `id` for the binding to refer to. With
`policy_engine_mode: any`, a member of any bound group is admitted. A
person's membership is set in Authentik by the operator, not in the
blueprint.

## Removing an application

Deleting entries, or the whole key, leaves every object in Authentik. The
removal is two merges.

1. Add `state: absent` to each entry, and order the entries so that nothing
   is removed before what refers to it: policy bindings, then the
   application, then the provider, then scope mappings made for it, then
   its group. For a proxy provider, take its line out of the outpost's
   `providers` list in the same change. For forwardAuth, take the annotation
   off the Ingress in the same change or before it.

   ```yaml
   - model: authentik_core.application
     state: absent
     identifiers:
       slug: <slug>
   ```

2. After Authentik has applied it, confirm the objects are gone:
   `just authentik-status` no longer lists the application, and for OIDC the
   discovery document answers 404.

   ```bash
   curl -sk -o /dev/null -w '%{http_code}\n' https://auth.almckay.io/application/o/<slug>/.well-known/openid-configuration
   ```

3. Remove the absent entries in a second merge.

Do not remove a group until its members and any other use of it have been
checked. A Secret that held the client's credentials goes in the second
merge, with its `global.env` lines.
