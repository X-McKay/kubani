"""Sanitized controller, Flux and routing snapshots. These tests never use a cluster."""

import json
import os
import shutil
from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest
import yaml

import check_drift
import cluster_checks as checks
from cluster_inventory import ROOTS, WORKLOADS
from kube_read import ReadError, Snapshot
import validate_cluster

ROOT = Path(__file__).resolve().parents[1]
KUST = "kustomizations.kustomize.toolkit.fluxcd.io"
HELM = "helmreleases.helm.toolkit.fluxcd.io"
SLICES = "endpointslices.discovery.k8s.io"


def resource(kind, name, namespace="monitoring", owner=None, ready=True):
    meta = dict(name=name, namespace=namespace, uid=name)
    if owner:
        meta["ownerReferences"] = [dict(uid=owner, controller=True)]
    return dict(
        kind=kind,
        metadata=meta,
        spec={},
        status={"conditions": [{"type": "Ready", "status": str(ready)}]},
    )


def service_snapshot():
    server = resource("Deployment", "prometheus-server")
    server["status"]["readyReplicas"] = 1
    service = resource("Service", "prometheus-server")
    backend = {
        "metadata": {
            "namespace": "monitoring",
            "labels": {"kubernetes.io/service-name": "prometheus-server"},
        },
        "endpoints": [{"addresses": ["10.0.0.1"], "conditions": {"ready": True}}],
    }
    return {"Deployment": [server], "StatefulSet": [], "services": [service], SLICES: [backend]}


def flux_snapshot():
    roots = [resource("Kustomization", n, "flux-system") for n in sorted(ROOTS)]
    for root in roots:
        root["spec"]["sourceRef"] = {"kind": "GitRepository", "name": "main"}
        root["status"]["lastAppliedRevision"] = "main@sha1:abc"
    return {KUST: roots, HELM: [resource("HelmRelease", "prometheus")]}


def test_outage_despite_redirect_and_applied_roots(monkeypatch):
    snap = service_snapshot() | flux_snapshot()
    snap["Deployment"][0]["status"]["readyReplicas"] = 0
    pod = resource("Pod", "server", ready=False)
    pod["status"].update(phase="Running", containerStatuses=[{"ready": True}, {"ready": False}])
    snap.update(pods=[pod], replicasets=[], DaemonSet=[], StatefulSet=[])
    snap[SLICES][0]["endpoints"][0]["conditions"]["ready"] = False
    snap[HELM][0]["status"]["conditions"].append(
        dict(type="Remediated", status="False", reason="UpgradeFailed")
    )
    monkeypatch.setattr(validate_cluster, "DNS", [])
    monkeypatch.setattr(validate_cluster, "TCP", {})
    with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "302")):
        assert all(c.status == "pass" for c in validate_cluster.network_checks(snap))
        assert next(checks.prometheus_ready()).status == "fail"
    assert all(
        c.status == "pass" for c in checks.flux_checks(snap) if c.check.startswith("Kustomization/")
    )
    for group in (
        checks.flux_checks,
        checks.pod_checks,
        checks.workload_checks,
        checks.endpoint_checks,
    ):
        assert any(c.status == "fail" and "monitoring/" in c.check for c in group(snap))


@pytest.mark.parametrize(
    "problem", ["missing service", "missing slice", "terminating", "not ready", None]
)
def test_required_backends(problem):
    snap = service_snapshot()
    if problem == "missing service":
        snap["services"].clear()
    elif problem == "missing slice":
        snap[SLICES].clear()
    elif problem:
        snap[SLICES][0]["endpoints"][0]["conditions"] = {
            "ready": problem != "not ready",
            "terminating": problem == "terminating",
        }
    result = next(c for c in checks.endpoint_checks(snap) if c.check.endswith("prometheus-server"))
    assert result.status == ("fail" if problem else "pass")


@pytest.mark.parametrize(
    "kind,name", [("Deployment", "vllm"), ("StatefulSet", "loki"), ("DaemonSet", "alloy")]
)
def test_partial_and_zero_workloads(kind, name):
    w = next(w for w in WORKLOADS if w.name == name)
    obj = resource(kind, name, w.namespace)
    obj["spec"]["replicas"] = 2
    for ready, state in [(0, "fail"), (1, "warn"), (2, "pass")]:
        obj["status"].update(
            readyReplicas=ready,
            desiredNumberScheduled=2,
            numberReady=ready,
            updatedReplicas=2,
            updatedNumberScheduled=2,
        )
        assert next(checks.workload_checks({kind: [obj]}, [w])).status == state


def test_history_requires_live_replacements_and_matching_controller_uids():
    dep = resource("Deployment", "vllm", "vllm")
    dep["status"]["readyReplicas"] = 1
    rs = resource("ReplicaSet", "rs", "vllm", owner="vllm")
    old = resource("Pod", "old", "vllm", owner="rs", ready=False)
    old["status"].update(phase="Failed", reason="UnexpectedAdmissionError")
    replacement = resource("Pod", "new", "vllm", owner="rs")
    replacement["status"]["phase"] = "Running"
    snap = dict(
        Deployment=[dep], DaemonSet=[], StatefulSet=[], replicasets=[rs], pods=[old, replacement]
    )
    assert next(checks.pod_checks(snap)).status == "skip"
    snap["pods"].pop()
    assert next(checks.pod_checks(snap)).status == "fail"
    snap["pods"].append(replacement)
    for owner in ("missing", "job", None):
        old["metadata"]["ownerReferences"] = [{"controller": True, "uid": owner}]
        assert next(checks.pod_checks(snap)).status == "fail"
    old["metadata"]["ownerReferences"] = [{"controller": True, "uid": "rs"}]
    old["status"]["phase"] = "Running"
    assert next(checks.pod_checks(snap)).status == "fail"


def test_inventory_matches_docs_and_bootstrapped_roots():
    assert sorted(check_drift.parse_service_tiers()) == sorted((w.tier, w.name) for w in WORKLOADS)
    manifests = ROOT / "infrastructure/gitops/flux-system"
    names = {
        o["metadata"]["name"]
        for path in manifests.glob("*.yaml")
        for o in yaml.safe_load_all(path.read_text())
        if o and o["kind"] == "Kustomization" and "sourceRef" in o.get("spec", {})
    }
    assert names == ROOTS


def test_flux_sources_and_expected_resources():
    snap = flux_snapshot()

    def errors():
        return [c for c in checks.flux_checks(snap) if c.status != "pass"]

    assert not errors()
    root = snap[KUST][0]
    root["status"]["lastAppliedRevision"] = "different"
    assert "mixed" in errors()[0].message
    root["spec"]["sourceRef"]["name"] = "other"
    assert not errors()
    root["spec"]["suspend"] = True
    assert "suspended" in errors()[0].message
    root["spec"]["suspend"] = False
    root["status"]["inventory"] = {
        "entries": [{"id": "ns_missing_helm.toolkit.fluxcd.io_HelmRelease"}]
    }
    assert "missing managed" in errors()[0].message
    snap[KUST].pop(0)
    assert "missing root" in errors()[0].message


def test_pending_and_failed_certificate():
    snap = flux_snapshot()
    snap[HELM][0]["metadata"]["generation"] = 5
    assert any("pending" in c.message for c in checks.flux_checks(snap))
    assert (
        next(
            checks.ready_checks(
                {"certificates": [resource("Certificate", "tls", ready=False)]}, "certificates"
            )
        ).status
        == "fail"
    )


def test_failed_read_is_cached_and_outweighs_failures(capsys):
    snap = Snapshot()
    with patch("kube_read.items", side_effect=ReadError("unavailable")) as fetch:
        results = list(validate_cluster.validate(snap, "quick"))
        with pytest.raises(ReadError):
            snap.get("nodes")
        fetch.assert_called_once()
    results.append(checks.Check("other", "fail", "failed"))
    assert validate_cluster.report("quick", results, True) == 2
    assert json.loads(capsys.readouterr().out)["summary"]["failed"] == 2


@pytest.mark.parametrize(
    "flags,mode", [([], "standard"), (["--quick"], "quick"), (["--full"], "full")]
)
def test_cli_compatibility_on_unreachable_api(flags, mode, tmp_path):
    for name in ("python3", "dirname"):
        (tmp_path / name).symlink_to(shutil.which(name))
    proc = subprocess.run(
        ["/bin/bash", "infrastructure/scripts/validate_cluster.sh", *flags, "--json"],
        env={**os.environ, "PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert proc.returncode == 2
    data = json.loads(proc.stdout)
    assert data["mode"] == mode and data["status"] == "unhealthy"
    assert {"summary", "timestamp", "failures", "warnings"} <= data.keys()


def test_rollout_surge_and_failed_internal_transport():
    snapshot = service_snapshot()
    server = snapshot["Deployment"][0]
    server["status"].update(updatedReplicas=1, replicas=2)
    assert checks.rollout_pending(server)
    with patch("cluster_checks.kubectl", side_effect=ReadError("transport")):
        assert next(checks.prometheus_ready()).status == "unknown"


def test_shared_probes_reuse_each_list_and_reject_missing_replacement():
    import live_service_probes as live

    data = service_snapshot()
    data.update(pods=[], replicasets=[], DaemonSet=[])
    data["Deployment"][0]["status"].update(updatedReplicas=1)
    with patch("kube_read.items", side_effect=lambda k: data[k]) as fetch:
        probes = dict(live.build_probes(False))
        for name in (
            "cluster.workloads",
            "cluster.required_service_endpoints",
            "cluster.no_unhealthy_pods",
        ):
            live.run_probe(name, probes[name])
        assert len(fetch.call_args_list) == len({call.args[0] for call in fetch.call_args_list})
        with pytest.raises(live.ProbeError, match="missing workload"):
            probes["cluster.workloads"]()


def test_flux_details_use_job_completion_and_named_sops_reference():
    snap = flux_snapshot()
    root = snap[KUST][0]
    root["spec"].update(
        healthChecks=[{"kind": "Job", "name": "migration", "namespace": "database"}],
        decryption={"provider": "sops", "secretRef": {"name": "example"}},
    )
    job = resource("Job", "migration", "database")
    snap["Job"] = [job]
    with patch("cluster_checks.kubectl", return_value="secret/example") as get:
        assert any(c.status == "fail" for c in checks.flux_checks(snap, details=True))
        assert get.call_args.args[-2:] == ("-o", "name")
        job["status"]["conditions"][0]["type"] = "Complete"
        assert all(c.status == "pass" for c in checks.flux_checks(snap, details=True))
