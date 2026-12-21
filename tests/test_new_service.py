"""`just new-service` scaffolds a directory that is right as it stands.

The script is run against a copy of the template in a temporary tree, so the
test never writes under infrastructure/gitops.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("infrastructure/scripts/ops/new_service.sh")
TEMPLATE = Path("infrastructure/gitops/_templates/service")

# The names a namespace's shared policies carry in this repository. A policy
# scaffolded under one of them would replace the shared one.
SHARED_POLICY_NAMES = {
    "default-deny-ingress",
    "allow-traefik-ingress",
    "allow-monitoring-scrape",
    "allow-dns-egress",
    "allow-same-namespace",
}


@pytest.fixture
def scaffold(tmp_path: Path):
    (tmp_path / SCRIPT).parent.mkdir(parents=True)
    shutil.copy2(ROOT / SCRIPT, tmp_path / SCRIPT)
    shutil.copytree(ROOT / TEMPLATE, tmp_path / TEMPLATE)
    (tmp_path / "infrastructure/gitops/apps").mkdir(parents=True)

    def run(name: str, namespace: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(tmp_path / SCRIPT), name, namespace],
            capture_output=True,
            text=True,
            check=False,
        )

    run.apps = tmp_path / "infrastructure/gitops/apps"
    return run


def documents(directory: Path) -> list[dict]:
    docs = []
    for file in sorted(directory.glob("*.yaml")):
        docs += [d for d in yaml.safe_load_all(file.read_text()) if d]
    return docs


def test_placeholders_are_replaced_with_the_arguments(scaffold):
    result = scaffold("web-api", "platform")
    assert result.returncode == 0, result.stderr
    target = scaffold.apps / "web-api"
    text = "".join(f.read_text() for f in target.iterdir())
    assert "SERVICE_NAME" not in text
    # SERVICE_NAME is a prefix of SERVICE_NAMESPACE; replacing it first once
    # produced the namespace "web-apiSPACE".
    assert "SPACE" not in text
    for doc in documents(target):
        if doc["kind"] == "Kustomization":
            assert doc["namespace"] == "platform"
        elif doc["kind"] == "Namespace":
            assert doc["metadata"]["name"] == "platform"
        else:
            assert doc["metadata"]["namespace"] == "platform", doc["kind"]


def test_the_templates_own_readme_is_not_copied(scaffold):
    scaffold("web-api", "platform")
    assert not (scaffold.apps / "web-api" / "README.md").exists()


def test_every_listed_resource_exists_and_the_namespace_is_not_listed(scaffold):
    scaffold("web-api", "platform")
    target = scaffold.apps / "web-api"
    listed = yaml.safe_load((target / "kustomization.yaml").read_text())["resources"]
    for name in listed:
        assert (target / name).is_file(), name
    assert "netpol.yaml" in listed
    assert "namespace.yaml" not in listed
    assert (target / "namespace.yaml").is_file()


def test_service_policies_do_not_take_a_shared_policys_name(scaffold):
    scaffold("web-api", "platform")
    policies = [
        d
        for d in yaml.safe_load_all(
            (scaffold.apps / "web-api" / "netpol.yaml").read_text()
        )
        if d
    ]
    assert policies
    for policy in policies:
        name = policy["metadata"]["name"]
        assert name.startswith("web-api-"), name
        assert name not in SHARED_POLICY_NAMES
        assert policy["spec"]["podSelector"]["matchLabels"] == {
            "app.kubernetes.io/name": "web-api"
        }


def test_the_workload_targets_the_platform_node(scaffold):
    scaffold("web-api", "platform")
    deployment = yaml.safe_load(
        (scaffold.apps / "web-api" / "deployment.yaml").read_text()
    )
    assert deployment["spec"]["template"]["spec"]["nodeSelector"] == {
        "topology.kubani.io/role": "platform"
    }


def test_an_existing_directory_and_a_bad_name_are_refused(scaffold):
    assert scaffold("web-api", "platform").returncode == 0
    again = scaffold("web-api", "platform")
    assert again.returncode == 1
    assert "refusing to overwrite" in again.stderr
    assert scaffold("Web_Api", "platform").returncode == 2


def test_the_skills_placeholder_check_sees_files_git_does_not_track_yet(scaffold):
    """Step 9 of the skill runs before anything is staged."""
    skill = (ROOT / ".agents/skills/new-service/SKILL.md").read_text()
    command = next(
        line.strip() for line in skill.splitlines() if "git grep" in line and "REPLACE_ME" in line
    )
    tree = scaffold.apps.parents[2]
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    assert scaffold("web-api", "platform").returncode == 0

    found = subprocess.run(
        command.replace("<name>", "web-api"),
        shell=True,
        cwd=tree,
        capture_output=True,
        text=True,
    )

    assert found.returncode == 0, found.stderr
    assert "deployment.yaml" in found.stdout and "REPLACE_ME" in found.stdout
