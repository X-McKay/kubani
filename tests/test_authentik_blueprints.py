"""The Authentik blueprints agree with themselves and with the Ingresses.

Authentik applies a blueprint minutes after a merge and reports a mistake
only in its own database. These checks catch, before the merge, the mistakes
that have cost a sign-in: a proxy provider the outpost does not serve, an
OAuth2 provider with no grant types, and an Ingress behind forwardAuth with
no provider for its hostname.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
GITOPS = ROOT / "infrastructure/gitops"
CONFIGMAP = GITOPS / "apps/authentik/blueprints-configmap.yaml"
MIDDLEWARE_ANNOTATION = "traefik.ingress.kubernetes.io/router.middlewares"
FORWARD_AUTH_SUFFIX = "-authentik-auth@kubernetescrd"


class Tag:
    """A blueprint tag such as !KeyOf, !Find or !Env, kept with its value."""

    def __init__(self, tag: str, value):
        self.tag = tag
        self.value = value

    def __repr__(self) -> str:
        return f"{self.tag} {self.value!r}"


class BlueprintLoader(yaml.SafeLoader):
    pass


def _tagged(loader: BlueprintLoader, suffix: str, node: yaml.Node) -> Tag:
    if isinstance(node, yaml.ScalarNode):
        return Tag(suffix, loader.construct_scalar(node))
    if isinstance(node, yaml.SequenceNode):
        return Tag(suffix, loader.construct_sequence(node, deep=True))
    return Tag(suffix, loader.construct_mapping(node, deep=True))


BlueprintLoader.add_multi_constructor("!", _tagged)


def blueprints() -> dict[str, dict]:
    data = yaml.safe_load(CONFIGMAP.read_text())["data"]
    return {
        name: yaml.load(text, Loader=BlueprintLoader) for name, text in data.items()
    }  # noqa: S506


BLUEPRINTS = blueprints()
ENTRIES = [
    (name, entry) for name, doc in BLUEPRINTS.items() for entry in doc["entries"]
]


def present(model: str) -> list[tuple[str, dict]]:
    return [
        (name, entry)
        for name, entry in ENTRIES
        if entry["model"] == model and entry.get("state", "present") != "absent"
    ]


def forward_auth_hosts() -> dict[str, Path]:
    hosts: dict[str, Path] = {}
    for file in GITOPS.rglob("*.yaml"):
        if any(part.startswith("_") for part in file.relative_to(GITOPS).parts):
            continue
        if file.name.endswith(".enc.yaml") or "Ingress" not in file.read_text():
            continue
        for doc in yaml.safe_load_all(file.read_text()):
            if not isinstance(doc, dict) or doc.get("kind") != "Ingress":
                continue
            annotations = doc["metadata"].get("annotations") or {}
            if FORWARD_AUTH_SUFFIX not in annotations.get(MIDDLEWARE_ANNOTATION, ""):
                continue
            for rule in doc["spec"].get("rules", []):
                hosts[rule["host"]] = file
    return hosts


@pytest.mark.parametrize("name", sorted(BLUEPRINTS))
def test_each_blueprint_is_instantiated_and_has_entries(name: str):
    doc = BLUEPRINTS[name]
    assert doc["version"] == 1
    assert doc["metadata"]["labels"]["blueprints.goauthentik.io/instantiate"] == "true"
    assert doc["entries"]
    for entry in doc["entries"]:
        assert entry.get("model"), entry
        assert entry.get("identifiers"), entry


def test_ids_are_unique_within_a_blueprint_and_key_references_resolve():
    for name, doc in BLUEPRINTS.items():
        ids = [e["id"] for e in doc["entries"] if "id" in e]
        assert len(ids) == len(set(ids)), f"{name}: duplicate id"

        def references(value):
            if isinstance(value, Tag):
                if value.tag == "KeyOf":
                    yield value.value
            elif isinstance(value, dict):
                for item in value.values():
                    yield from references(item)
            elif isinstance(value, list):
                for item in value:
                    yield from references(item)

        for entry in doc["entries"]:
            for key in references(entry):
                assert key in ids, (
                    f"{name}: !KeyOf {key} names no entry in the same blueprint"
                )


def test_the_outpost_serves_every_proxy_provider():
    providers = present("authentik_providers_proxy.proxyprovider")
    outposts = present("authentik_outposts.outpost")
    assert len(outposts) == 1, (
        "one entry sets the outpost's provider list; a second would replace it"
    )
    outpost_file, outpost = outposts[0]
    served = {tag.value for tag in outpost["attrs"]["providers"]}
    for name, provider in providers:
        # !KeyOf resolves only inside one blueprint.
        assert name == outpost_file, (
            f"{provider['id']} must be in {outpost_file}, beside the outpost"
        )
        assert provider["id"] in served, (
            f"{provider['id']} is not in the outpost's providers list"
        )


def test_every_proxy_provider_has_an_application():
    for name, provider in present("authentik_providers_proxy.proxyprovider"):
        applications = [
            app
            for app_file, app in present("authentik_core.application")
            if app_file == name
            and isinstance(app["attrs"].get("provider"), Tag)
            and app["attrs"]["provider"].value == provider["id"]
        ]
        assert len(applications) == 1, f"{provider['id']} needs exactly one application"


def test_every_oauth2_provider_sets_its_grant_types():
    # A provider created by blueprint without grant_types gets an empty list,
    # and every authorize call then fails with invalid_request.
    providers = present("authentik_providers_oauth2.oauth2provider")
    assert providers
    for name, provider in providers:
        assert provider["attrs"].get("grant_types"), (
            f"{name}: {provider['id']} has no grant_types"
        )


def test_a_confidential_client_takes_its_secret_from_the_environment():
    for name, provider in present("authentik_providers_oauth2.oauth2provider"):
        attrs = provider["attrs"]
        if attrs.get("client_type") != "confidential":
            assert "client_secret" not in attrs, (
                f"{name}: a public client has no secret"
            )
            continue
        secret = attrs.get("client_secret")
        assert isinstance(secret, Tag) and secret.tag == "Env", (
            f"{name}: {provider['id']} must read client_secret with !Env"
        )


def test_every_ingress_behind_forward_auth_has_a_proxy_provider():
    external = {
        provider["attrs"]["external_host"]
        for _, provider in present("authentik_providers_proxy.proxyprovider")
    }
    hosts = forward_auth_hosts()
    assert hosts, "no Ingress uses the forwardAuth middleware; the scan is broken"
    for host, file in hosts.items():
        assert f"https://{host}" in external, (
            f"{file.relative_to(ROOT)}: {host} is behind forwardAuth with no proxy provider"
        )
