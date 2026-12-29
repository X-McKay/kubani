import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest

from ops import capacity as cap

NOW = datetime.now(timezone.utc)


def sample(memory, age=0):
    return {
        "metadata": {"name": "strix"},
        "usage": {"memory": memory},
        "timestamp": (NOW - timedelta(seconds=age)).isoformat(),
    }


def node(alloc="10Gi"):
    return {"metadata": {"name": "strix"}, "status": {"allocatable": {"memory": alloc}}}


def pod(phase="Running", name="pod"):
    return {
        "metadata": {"namespace": "ns", "name": name},
        "status": {"phase": phase},
        "spec": {
            "nodeName": "strix",
            "containers": [{"resources": {"requests": {"cpu": "50m", "memory": "1Gi"}}}],
        },
    }


@pytest.mark.parametrize(
    "used,expected", [("8192Mi", "ok"), ("8589934593", "over"), ("8G", "ok"), ("8.6e9", "over")]
)
def test_exact_threshold_without_prometheus(used, expected):
    row = {"node": "strix"}
    with patch("subprocess.run", side_effect=AssertionError("unexpected external call")):
        cap.measure(row, node(), sample(used, 120), NOW, Decimal(80))
    assert row["status"] == expected
    assert (row["headroom_gib"] < 0) == (expected == "over")
    assert row["host_available_bytes"] is None


@pytest.mark.parametrize(
    "alloc,metric",
    [
        ("10Gi", sample("1Gi", 121)),
        ("0", sample("1Mi")),
        ("1Gi", {}),
        (None, sample("1Mi")),
        ("1Gi", sample("NaN")),
        ("1Gi", sample("1Mi", -1)),
    ],
)
def test_unusable_sample_or_denominator(alloc, metric):
    with pytest.raises(ValueError):
        cap.measure({"node": "strix"}, node(alloc), metric, NOW, Decimal(80))


@pytest.mark.parametrize(
    "data",
    [
        "",
        "| strix | 80 |\n| strix | 60 |",
        "| x | NaN |",
        "| x | 101 |",
        "| x | 0 |",
        "| | 80 |",
        "| x |",
        "| x | 70",
    ],
)
def test_bad_ledger(tmp_path, data):
    path = tmp_path / "ledger.md"
    path.write_text("| Node | Mem ceiling % |\n|---|---|\n" + data + "\n")
    with pytest.raises(ValueError):
        cap.parse_ledger(path)


def test_offline_json(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["capacity", "--offline", "--json"])
    with patch.object(cap, "items", side_effect=AssertionError):
        assert cap.main() == 0
    assert json.loads(capsys.readouterr().out)["ledger"] == {
        "asio": 65,
        "rig0": 75,
        "sparky": 80,
        "strix": 80,
    }


@pytest.mark.parametrize(
    "nodes,metrics",
    [
        ([], []),
        ([node()], []),
        ([node()], [sample("1Gi")] * 2),
        ([node(), {"metadata": {"name": "unknown"}}], [sample("9Gi")]),
        ([node()], cap.ReadError("down")),
    ],
)
def test_incomplete_evidence(nodes, metrics):
    with patch.object(cap, "items", side_effect=[nodes, metrics, [], []]):
        report = cap.collect({"strix": Decimal(80)})
    assert cap.verdict(report) == 2
    assert any("reason" in row for row in report["nodes"])


def test_pod_diagnostics_do_not_mask_breach_or_count_terminal_requests():
    pods = [pod(), pod("Failed", "old"), pod("Succeeded", "job")]
    with patch.object(
        cap, "items", side_effect=[[node()], [sample("9Gi")], pods, cap.ReadError("no PodMetrics")]
    ):
        result = cap.collect({"strix": Decimal(80)})
    assert cap.verdict(result) == 1
    assert "PodMetrics" in result["diagnostics"][0]
    assert result["requests"] == {"ns": {"cpu_m": 50, "mem_bytes": cap.GIB}}
    metrics = {
        ("ns", p["metadata"]["name"]): dict(sample("1Gi"), containers=[sample("1Gi")]) for p in pods
    }
    row = result["nodes"][0]
    cap.attribute(row, cap.active_pods(pods), metrics, NOW)
    assert row["largest_pods"] == [{"pod": "ns/pod", "bytes": cap.GIB}]
    assert row["unattributed_bytes"] == 8 * cap.GIB


def test_sparky_floor_is_independent_of_working_set():
    row = {"node": "sparky"}
    with patch.object(cap, "host_available", return_value=14 * cap.GIB):
        cap.measure(row, node(), sample("2Gi"), NOW, Decimal(80))
    assert row["status"] == "ok" and cap.verdict({"nodes": [row]}) == 1


def test_live_json_during_monitoring_outage(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["capacity", "--json"])
    host = node()
    host["status"]["addresses"] = [{"type": "InternalIP", "address": "100.64.0.1"}]
    with (
        patch.object(cap, "parse_ledger", return_value={"strix": Decimal(80)}),
        patch.object(cap, "items", side_effect=[[host], [sample("9Gi")], [], []]),
        patch("subprocess.run", side_effect=OSError("unavailable")),
    ):
        assert cap.main() == 1
    row = json.loads(capsys.readouterr().out)["nodes"][0]
    assert row["status"] == "over" and row["host_available_bytes"] is None


def test_largest_five_subtract_all_measured_pods():
    pods = cap.active_pods([pod(name=str(i)) for i in range(7)])
    metrics = {
        key: dict(sample("1Mi", 121 if key[1] == "0" else 0), containers=[sample("1Mi")])
        for key in pods
    }
    row = {"node": "strix", "working_set_bytes": 7 * 2**20}
    cap.attribute(row, pods, metrics, NOW)
    assert len(row["largest_pods"]) == 5
    assert row["unattributed_bytes"] == 2**20
    assert "6/7" in row["pod_diagnostic"]
