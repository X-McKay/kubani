#!/usr/bin/env python3
"""Compare fresh Kubernetes working sets with the capacity ledger, without Prometheus."""

import argparse
import ipaddress
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

# Also invoked directly by node_maintenance.sh outside the uv environment.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kube_read import ReadError, items

LEDGER = Path(__file__).resolve().parents[3] / "docs/infrastructure/cluster/capacity.md"
METRICS = "/apis/metrics.k8s.io/v1beta1"
GIB = 2**30
MAX_AGE = 120
SPARKY_FLOOR = 15 * GIB
UNITS = {"": 1, "n": Decimal("1e-9"), "u": Decimal("1e-6"), "m": Decimal(".001"), "k": 1000}
for power, unit in enumerate("KMGTPE", 1):
    UNITS[unit] = 1000**power
    UNITS[unit + "i"] = 1024**power


def quantity(value):
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)([a-zA-Z]*)", str(value))
    if not match or match[2] not in UNITS:
        raise ValueError("invalid quantity")
    return Decimal(match[1]) * UNITS[match[2]]


def parse_ledger(path):
    lines = path.read_text().splitlines()

    def cells(line):
        return [v.strip() for v in line.strip()[1:-1].split("|")]

    for i, line in enumerate(lines):
        headers = cells(line)
        if "Node" in headers and "Mem ceiling %" in headers:
            break
    else:
        raise ValueError("missing capacity table")
    if headers.count("Node") != 1 or headers.count("Mem ceiling %") != 1:
        raise ValueError("duplicate ledger header")
    if (
        i + 1 >= len(lines)
        or len(cells(lines[i + 1])) != len(headers)
        or not all(re.fullmatch(":?-+:?", v) for v in cells(lines[i + 1]))
    ):
        raise ValueError("invalid ledger separator")
    ledger = {}
    for number, line in enumerate(lines[i + 2 :], i + 3):
        if not line.strip():
            break
        row = cells(line)
        if (
            not line.strip().startswith("|")
            or not line.strip().endswith("|")
            or len(row) != len(headers)
        ):
            raise ValueError(f"malformed ledger row {number}")
        name = row[headers.index("Node")]
        raw = row[headers.index("Mem ceiling %")].removesuffix("%")
        if not re.fullmatch("[a-z0-9][a-z0-9.-]*", name) or name in ledger:
            raise ValueError(f"invalid or duplicate node in row {number}")
        if not re.fullmatch(r"\d+(\.\d+)?", raw) or not 0 < Decimal(raw) <= 100:
            raise ValueError(f"invalid ceiling for {name}")
        ledger[name] = Decimal(raw)
    if not ledger:
        raise ValueError("empty capacity policy")
    return ledger


def age_seconds(sample, now):
    stamp = datetime.fromisoformat(sample["timestamp"].replace("Z", "+00:00"))
    return (now - stamp).total_seconds()


def host_available(node):
    """Read Linux MemAvailable directly from Kubani's tailnet node exporters."""
    for entry in node.get("status", {}).get("addresses", []):
        if entry["type"] != "InternalIP":
            continue
        try:
            ip = ipaddress.ip_address(entry["address"])
        except ValueError:
            continue
        if ip not in ipaddress.ip_network("100.64.0.0/10"):
            continue
        try:
            data = subprocess.run(
                ["curl", "--noproxy", "*", "-fsS", "--max-time", "3", f"http://{ip}:9100/metrics"],
                timeout=5,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            for line in data.splitlines():
                if line.startswith("node_memory_MemAvailable_bytes "):
                    return int(quantity(line.split()[1]))
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
    return None


def active_pods(pods):
    return {
        (p["metadata"]["namespace"], p["metadata"]["name"]): p
        for p in pods
        if p.get("status", {}).get("phase") not in {"Failed", "Succeeded"}
    }


def requests_by_namespace(pods):
    sums = {}
    for (ns, _), pod in pods.items():
        bucket = sums.setdefault(ns, {"cpu_m": 0, "mem_bytes": 0})
        for container in pod["spec"]["containers"]:
            req = container.get("resources", {}).get("requests", {})
            bucket["cpu_m"] += float(quantity(req.get("cpu", 0)) * 1000)
            bucket["mem_bytes"] += float(quantity(req.get("memory", 0)))
    return sums


def attribute(row, pods, metrics, now):
    measured = []
    eligible = 0
    for (ns, name), pod in pods.items():
        if pod["spec"].get("nodeName") != row["node"]:
            continue
        eligible += 1
        sample = metrics.get((ns, name))
        if not sample or not sample.get("containers"):
            continue
        try:
            if not 0 <= age_seconds(sample, now) <= MAX_AGE:
                continue
            usage = sum(quantity(c["usage"]["memory"]) for c in sample["containers"])
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        measured.append({"pod": f"{ns}/{name}", "bytes": int(usage)})
    if eligible > len(measured):
        row["pod_diagnostic"] = f"fresh PodMetrics for {len(measured)}/{eligible} active pods"
    if measured:
        row["largest_pods"] = sorted(measured, key=lambda p: -p["bytes"])[:5]
        row["unattributed_bytes"] = row["working_set_bytes"] - sum(p["bytes"] for p in measured)
    else:
        row["pod_diagnostic"] = "no fresh PodMetrics"


def measure(row, node, sample, now, ceiling):
    status = node.get("status", {})
    row["memory_pressure"] = next(
        (c["status"] for c in status.get("conditions", []) if c["type"] == "MemoryPressure"),
        "Unknown",
    )
    available = host_available(node)
    row["host_available_bytes"] = available
    if row["node"] == "sparky":
        row["unified_memory"] = (
            "unknown" if available is None else "low" if available < SPARKY_FLOOR else "ok"
        )
    try:
        alloc = quantity(status["allocatable"]["memory"])
        if alloc <= 0:
            raise ValueError
        row["allocatable_bytes"] = int(alloc)
    except (KeyError, ValueError, TypeError):
        raise ValueError("missing or invalid Node allocatable memory") from None
    try:
        row["timestamp"] = sample["timestamp"]
        age = age_seconds(sample, now)
        row["age_seconds"] = age
        used = quantity(sample["usage"]["memory"])
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ValueError("missing or invalid NodeMetrics sample") from None
    if not 0 <= age <= MAX_AGE:
        raise ValueError("stale or future NodeMetrics timestamp")
    headroom = alloc * ceiling / 100 - used
    row.update(
        working_set_bytes=int(used),
        percent=float(used * 100 / alloc),
        headroom_gib=float(headroom / GIB),
        status="over" if headroom < 0 else "ok",
    )


def collect(ledger):
    report = {"nodes": [], "diagnostics": []}
    sources = []
    duplicates = set()
    for source in ("nodes", METRICS + "/nodes"):
        try:
            records = items(source)
        except ReadError as exc:
            report["diagnostics"].append(f"{source}: {exc}")
            records = []
        counts = Counter(r["metadata"]["name"] for r in records)
        duplicates.update(n for n, count in counts.items() if count > 1)
        sources.append({r["metadata"]["name"]: r for r in records})
    nodes, samples = sources
    now = datetime.now(timezone.utc)
    report["timestamp"] = now.isoformat()
    for name in sorted(ledger.keys() | nodes.keys() | samples.keys()):
        row = {
            "node": name,
            "status": "unknown",
            "ceiling": float(ledger[name]) if name in ledger else None,
        }
        report["nodes"].append(row)
        if name not in ledger:
            row["reason"] = "unexpected node missing from ledger"
        elif name in duplicates:
            row["reason"] = "duplicate Node or NodeMetrics"
        elif name not in nodes:
            row["reason"] = "missing Node"
        else:
            try:
                measure(row, nodes[name], samples.get(name, {}), now, ledger[name])
            except ValueError as exc:
                row["reason"] = str(exc)
    try:
        pods = active_pods(items("pods"))
        report["requests"] = requests_by_namespace(pods)
        over = [r for r in report["nodes"] if r["status"] == "over"]
        if over:
            metrics = {
                (m["metadata"]["namespace"], m["metadata"]["name"]): m
                for m in items(METRICS + "/pods")
            }
            for row in over:
                attribute(row, pods, metrics, datetime.now(timezone.utc))
    except (ReadError, KeyError, ValueError, TypeError) as exc:
        report["diagnostics"].append(f"pod diagnostics unavailable: {exc}")
    return report


def verdict(report):
    if "error" in report or any(r["status"] == "unknown" for r in report["nodes"]):
        return 2
    return int(
        any(r["status"] == "over" or r.get("unified_memory") == "low" for r in report["nodes"])
    )


def render(report):
    if "error" in report:
        print(report["error"])
        return
    if "ledger" in report:
        for name, ceiling in report["ledger"].items():
            print(f"{name:10} ceiling {ceiling:g}%")
        return
    print("Node       Working set / allocatable     Used    Ceiling   Headroom     Age   Gate")
    for row in report["nodes"]:
        name = row["node"]
        if row["status"] == "unknown":
            print(f"{name:10} UNKNOWN {row['reason']} {row.get('timestamp', '')}")
        else:
            print(
                f"{name:10} {row['working_set_bytes'] / GIB:7.2f} / {row['allocatable_bytes'] / GIB:7.2f} GiB"
                f"   {row['percent']:6.2f}%   {row['ceiling']:5g}%  {row['headroom_gib']:+7.2f} GiB"
                f" {row['age_seconds']:5.1f}s   {row['status'].upper()}"
            )
        if "memory_pressure" in row:
            available = row["host_available_bytes"]
            host = "unknown" if available is None else f"{available / GIB:.2f} GiB"
            print(f"  Host available {host}, MemoryPressure={row['memory_pressure']}")
        if name == "rig0":
            print("  Workstation processes share the node. Allocatable excludes the reservation.")
        if "unified_memory" in row:
            print(f"  Unified memory floor {SPARKY_FLOOR / GIB:g} GiB: {row['unified_memory']}")
        for pod in row.get("largest_pods", []):
            print(f"  {pod['pod']} {pod['bytes'] / GIB:.2f} GiB")
        if "unattributed_bytes" in row:
            print(
                f"  Unattributed (node minus all measured pods) {row['unattributed_bytes'] / GIB:+.2f} GiB"
            )
        if "pod_diagnostic" in row:
            print("  " + row["pod_diagnostic"])
    if "requests" in report:
        print("Active container requests by namespace (declared)")
        for ns, req in sorted(report["requests"].items()):
            print(f"  {ns:30} {req['cpu_m'] / 1000:6.2f} cores {req['mem_bytes'] / GIB:6.2f} GiB")
    for note in report["diagnostics"]:
        print(note)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        ledger = parse_ledger(LEDGER)
        report = (
            {"ledger": {n: float(v) for n, v in ledger.items()}}
            if args.offline
            else collect(ledger)
        )
    except (OSError, ValueError) as exc:
        report = {"error": str(exc)}
    if args.json:
        print(json.dumps(report))
    else:
        render(report)
    return 0 if "ledger" in report else verdict(report)


if __name__ == "__main__":
    sys.exit(main())
