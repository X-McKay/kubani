"""Focused cluster and Flux validation. Keep the original shell entry points."""

import argparse
import json
import socket
import subprocess
from dataclasses import asdict
from datetime import datetime, timezone

from cluster_checks import (
    Check,
    endpoint_checks,
    flux_checks,
    key,
    pod_checks,
    prometheus_ready,
    ready_checks,
    workload_checks,
)
from cluster_inventory import DNS, HTTPS, TCP
from kube_read import ReadError, Snapshot


def network_checks(snapshot):
    traefik = next((s for s in snapshot.get("services") if key(s) == "kube-system/traefik"), {})
    ips = {
        i["ip"]
        for i in traefik.get("status", {}).get("loadBalancer", {}).get("ingress", [])
        if i.get("ip")
    }
    for host in sorted(DNS):
        try:
            addresses = set(socket.gethostbyname_ex(host)[2])
            yield Check(
                f"dns-{host}",
                "pass" if addresses and addresses <= ips else "warn",
                f"{sorted(addresses)} (Traefik {sorted(ips)})",
            )
        except OSError:
            yield Check(f"dns-{host}", "fail", "lookup failed")
    for host in sorted(HTTPS):
        try:
            code = subprocess.run(
                [
                    "curl",
                    "-s",
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    "--connect-timeout",
                    "5",
                    "--max-time",
                    "10",
                    f"https://{host}",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=12,
            ).stdout
            status = "pass" if code in {"200", "301", "302", "303", "401", "403"} else "warn"
            yield Check(f"https-{host}", status, f"public route only, HTTP {code}")
        except OSError:
            yield Check(f"https-{host}", "unknown", "curl unavailable")
        except subprocess.SubprocessError:
            yield Check(f"https-{host}", "fail", "connection failed")
    for host, port in TCP.items():
        try:
            with socket.create_connection((host, port), timeout=3):
                yield Check(f"tcp-{host}", "pass", f"port {port} open")
        except OSError:
            yield Check(f"tcp-{host}", "fail", f"cannot connect on port {port}")


def validate(snapshot, mode):
    # Stop on an unreachable API, then continue independent groups on collection errors.
    try:
        snapshot.get("nodes")
    except ReadError as exc:
        yield Check("Kubernetes API", "unknown", str(exc))
        return
    groups = [(flux_checks, (snapshot, mode == "flux"))]
    if mode != "flux":
        groups.extend((fn, (snapshot,)) for fn in (workload_checks, endpoint_checks, pod_checks))
    if mode in ("standard", "full"):
        groups.extend([(network_checks, (snapshot,)), (prometheus_ready, ())])
    if mode == "full":
        groups.extend((ready_checks, (snapshot, kind)) for kind in ("certificates", "nodes"))
    for fn, args in groups:
        try:
            yield from fn(*args)
        except ReadError as exc:
            yield Check(fn.__name__, "unknown", str(exc))


def report(mode, results, as_json):
    failures = [r for r in results if r.status in ("fail", "unknown")]
    warnings = [r for r in results if r.status == "warn"]
    status = "unhealthy" if failures else "warning" if warnings else "healthy"
    skipped = sum(r.status == "skip" for r in results)
    summary = dict(
        total=len(results),
        passed=len(results) - len(failures) - len(warnings) - skipped,
        skipped=skipped,
        warnings=len(warnings),
        failed=len(failures),
    )
    if as_json:

        def brief(rows):
            return [{"check": r.check, "message": r.message} for r in rows]

        print(
            json.dumps(
                dict(
                    status=status,
                    mode=mode,
                    timestamp=datetime.now(timezone.utc).isoformat(),
                    summary=summary,
                    failures=brief(failures),
                    warnings=brief(warnings),
                    checks=[asdict(r) for r in results],
                )
            )
        )
    else:
        for result in results:
            print(f"[{result.status.upper()}] {result.check}: {result.message}")
        print(f"{status} ({mode}) " + ", ".join(f"{n} {key}" for key, n in summary.items()))
    return 2 if any(r.status == "unknown" for r in failures) else int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("quick", "full", "flux"):
        modes.add_argument("--" + mode, dest="mode", action="store_const", const=mode)
    parser.set_defaults(mode="standard")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    return report(args.mode, list(validate(Snapshot(), args.mode)), args.json)


if __name__ == "__main__":
    raise SystemExit(main())
