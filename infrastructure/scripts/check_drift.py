#!/usr/bin/env python3
"""Report drift between what this repo claims and what actually exists.

Four independent comparators, each answering a question that went unasked
long enough to cause real problems:

  1. scripts vs manifests  — validate_cluster.sh checked chat.almckay.io and
     gitops.almckay.io for months after those services were deleted, reporting
     six failures against a healthy cluster.
  2. docs vs manifests     — the Traefik README described two TCP entry points
     when there were four.
  3. docs vs cluster       — the Service Tiers table called Prometheus and
     Grafana "Always on" while both sat at replicas: 0.
  4. pinned copies vs cluster — apps/agent-platform/ca-bundle.yaml pins the
     public cert of a root CA that cert-manager mints in-cluster. If that
     Secret is ever lost (rebuild from Git, restore without it), cert-manager
     silently mints a new key and every sandbox and Redis client fails TLS.

Comparators 1 and 2 are offline and deterministic, so they run in CI.
Comparators 3 and 4 need a cluster and are skipped when none is reachable.

Drift is advisory. This exits 0 even when it finds something, unless --strict
is passed, because resolving drift often needs cluster access or a judgement
call and a blocking check would strand anyone working offline.

Usage:
    check_drift.py [--strict] [--no-cluster] [--json]
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from cluster_checks import workload_checks
from cluster_inventory import DNS, TCP, WORKLOADS
from kube_read import Snapshot

try:
    import yaml
except ImportError:  # pragma: no cover
    print("ERROR: PyYAML is required (uv run ...)", file=sys.stderr)
    raise SystemExit(2) from None

REPO = Path(__file__).resolve().parents[2]
GITOPS = REPO / "infrastructure" / "gitops"
SCRIPTS = REPO / "infrastructure" / "scripts"
DOCS_ROOTS = (REPO / "docs", REPO / ".claude", GITOPS)

DOMAIN = "almckay.io"
HOST_RE = re.compile(rf"\b([a-z0-9][a-z0-9-]*\.{re.escape(DOMAIN)})\b")

# Narrative documents: plans discuss things that do not exist yet or no longer
# do. They do not claim to describe current state, so drift in them is expected
# rather than a finding.
HISTORICAL_PATH_MARKERS = ("/docs/plans/",)

# Generic stand-ins used in how-to examples ("create an Ingress for
# myapp.almckay.io"). Deliberately a short, explicit list rather than a fuzzy
# rule: a real retired service must still be reported. `cluster.almckay.io`, for
# instance, is a live claim about Headlamp and is not exempt.
PLACEHOLDER_SUBDOMAINS = frozenset(
    {"myapp", "myservice", "newapp", "example", "yourapp", "your-app", "app", "service"}
)


def is_placeholder_host(host: str) -> bool:
    return host.split(".", 1)[0] in PLACEHOLDER_SUBDOMAINS


@dataclass
class Findings:
    scripts_vs_manifests: list[str] = field(default_factory=list)
    docs_vs_manifests: list[str] = field(default_factory=list)
    docs_vs_cluster: list[str] = field(default_factory=list)
    pinned_vs_cluster: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def total(self) -> int:
        return (
            len(self.scripts_vs_manifests)
            + len(self.docs_vs_manifests)
            + len(self.docs_vs_cluster)
            + len(self.pinned_vs_cluster)
        )


# ---------------------------------------------------------------- manifests


def iter_manifest_docs():
    for path in sorted(GITOPS.rglob("*.yaml")):
        try:
            for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")):
                if isinstance(doc, dict):
                    yield path, doc
        except (yaml.YAMLError, UnicodeDecodeError):
            continue


def manifest_facts() -> dict:
    """Collect what the manifests actually declare."""
    ingress_hosts: set[str] = set()
    workloads: set[tuple[str, str, str]] = set()
    entrypoints_defined: set[str] = set()
    entrypoints_used: set[str] = set()

    for path, doc in iter_manifest_docs():
        kind = doc.get("kind")
        meta = doc.get("metadata") or {}
        name = meta.get("name")

        if kind == "Ingress":
            for rule in (doc.get("spec") or {}).get("rules") or []:
                if isinstance(rule, dict) and rule.get("host"):
                    ingress_hosts.add(str(rule["host"]).strip().lower())

        if kind in {"Deployment", "StatefulSet", "DaemonSet", "HelmRelease"} and name:
            workloads.add((meta.get("namespace", "default"), kind, name))

        if kind == "IngressRouteTCP":
            for ep in (doc.get("spec") or {}).get("entryPoints") or []:
                entrypoints_used.add(str(ep).strip().lower())

        # Traefik entry points live in a HelmChartConfig values blob.
        if kind == "HelmChartConfig" and name == "traefik":
            values = (doc.get("spec") or {}).get("valuesContent") or ""
            for match in re.finditer(r"--entrypoints\.([a-z0-9-]+)\.address", str(values)):
                entrypoints_defined.add(match.group(1).lower())

    return {
        "ingress_hosts": ingress_hosts,
        "workloads": workloads,
        "entrypoints_defined": entrypoints_defined,
        "entrypoints_used": entrypoints_used,
    }


# ------------------------------------------------------------------ scripts


def parse_bash_hosts(text: str) -> set[str]:
    return {
        m.group(1).lower()
        for m in HOST_RE.finditer(text)
        if not is_placeholder_host(m.group(1).lower())
    }


def compare_scripts_to_manifests(facts: dict, findings: Findings) -> None:
    known_hosts = set(facts["ingress_hosts"]) | TCP.keys()
    for host in sorted(DNS - known_hosts):
        findings.scripts_vs_manifests.append(f"validation probes {host}, which no manifest defines")
    for w in WORKLOADS:
        # K3s builtins and bootstrapped Flux controllers live outside the workload manifests.
        if (
            w.namespace not in {"kube-system", "flux-system"}
            and (w.namespace, w.kind, w.name) not in facts["workloads"]
            and (w.namespace, "HelmRelease", w.chart or w.name) not in facts["workloads"]
        ):
            findings.scripts_vs_manifests.append(f"no workload or HelmRelease declares {w.key}")

    for name in ("verify_services.sh", "validate_pods.sh"):
        path = SCRIPTS / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for host in parse_bash_hosts(text):
            if host not in known_hosts:
                findings.scripts_vs_manifests.append(
                    f"{name} references {host}, which no manifest defines"
                )

    # web and websecure are k3s Traefik's built-in entry points; only the
    # extra TCP ones are declared in traefik-config.
    builtin_entrypoints = {"web", "websecure"}
    for ep in sorted(
        facts["entrypoints_used"] - facts["entrypoints_defined"] - builtin_entrypoints
    ):
        findings.scripts_vs_manifests.append(
            f"IngressRouteTCP uses Traefik entry point '{ep}', which traefik-config does not define"
        )


# --------------------------------------------------------------------- docs


def iter_doc_files():
    for root in DOCS_ROOTS:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.md")):
            if any(marker in path.as_posix() for marker in HISTORICAL_PATH_MARKERS):
                continue
            yield path


def compare_docs_to_manifests(facts: dict, findings: Findings) -> None:
    known_hosts = set(facts["ingress_hosts"]) | TCP.keys()
    tiers = {(w.tier, w.name) for w in WORKLOADS}
    for tier, name in sorted(tiers.symmetric_difference(parse_service_tiers())):
        findings.docs_vs_manifests.append(f"service tier mismatch for {tier} {name}")

    for path in iter_doc_files():
        rel = path.relative_to(REPO)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for host in sorted(parse_bash_hosts(text)):
            if host not in known_hosts:
                findings.docs_vs_manifests.append(
                    f"{rel} references {host}, which no manifest defines"
                )


# ------------------------------------------------------------------ cluster


TIER_ROW_RE = re.compile(r"^\|\s*(Core|Platform|Optional)\s*\|(.+?)\|(.+?)\|\s*$")


def parse_service_tiers() -> list[tuple[str, str]]:
    """Return (tier, service) from the Service Tiers table."""
    path = REPO / "docs" / "infrastructure" / "cluster" / "cluster-stability.md"
    if not path.is_file():
        return []
    rows: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = TIER_ROW_RE.match(line.strip())
        if not m:
            continue
        tier = m.group(1)
        for svc in m.group(2).split(","):
            svc = svc.strip().strip("`")
            if svc:
                rows.append((tier, svc))
    return rows


def compare_docs_to_cluster(findings: Findings) -> None:
    for result in workload_checks(Snapshot()):
        if result.status == "unknown":
            findings.skipped.append(f"docs vs cluster: {result.message}")
        elif result.status in {"fail", "warn"}:
            findings.docs_vs_cluster.append(f"{result.check}: {result.message}")


# Static copies of in-cluster public material: (repo file, ConfigMap key,
# namespace, Secret, Secret key). Only the public key of the Secret is read.
PINNED_CERTS = (
    (
        GITOPS / "apps" / "agent-platform" / "ca-bundle.yaml",
        "ca.crt",
        "cert-manager",
        "agents-internal-root-ca",
        "ca.crt",
    ),
)


def _pem_body(text: str) -> str:
    return "".join(
        line.strip() for line in text.splitlines() if line.strip() and "-----" not in line
    )


def compare_pinned_certs_to_cluster(findings: Findings) -> None:
    for path, cm_key, namespace, secret, secret_key in PINNED_CERTS:
        rel = path.relative_to(REPO)
        try:
            docs = [d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d]
            pinned = docs[0]["data"][cm_key]
        except (OSError, KeyError, IndexError, TypeError, yaml.YAMLError):
            findings.skipped.append(f"pinned vs cluster: {rel} unreadable")
            continue
        if "BEGIN CERTIFICATE" not in pinned:
            findings.skipped.append(f"pinned vs cluster: {rel} still holds a placeholder")
            continue
        jsonpath = "{.data." + secret_key.replace(".", "\\.") + "}"
        try:
            out = subprocess.run(
                ["kubectl", "get", "secret", "-n", namespace, secret, "-o", f"jsonpath={jsonpath}"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            findings.skipped.append("pinned vs cluster: no reachable cluster")
            return
        if out.returncode != 0 or not out.stdout.strip():
            findings.skipped.append(f"pinned vs cluster: cannot read {namespace}/{secret}")
            continue
        live = base64.b64decode(out.stdout.strip()).decode("ascii", "replace")
        if _pem_body(live) != _pem_body(pinned):
            findings.pinned_vs_cluster.append(
                f"{rel} {cm_key} differs from {namespace}/{secret} {secret_key}: the CA "
                "was re-issued; copy the new public cert (command in the file header)"
            )


# --------------------------------------------------------------------- main


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict", action="store_true", help="exit non-zero when drift is found"
    )
    parser.add_argument(
        "--no-cluster", action="store_true", help="skip cluster-dependent comparators"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()

    findings = Findings()
    facts = manifest_facts()

    compare_scripts_to_manifests(facts, findings)
    compare_docs_to_manifests(facts, findings)
    if args.no_cluster:
        findings.skipped.append("docs vs cluster: --no-cluster")
        findings.skipped.append("pinned vs cluster: --no-cluster")
    else:
        compare_docs_to_cluster(findings)
        compare_pinned_certs_to_cluster(findings)

    if args.json:
        print(
            json.dumps(
                {
                    "total": findings.total(),
                    "scripts_vs_manifests": findings.scripts_vs_manifests,
                    "docs_vs_manifests": findings.docs_vs_manifests,
                    "docs_vs_cluster": findings.docs_vs_cluster,
                    "pinned_vs_cluster": findings.pinned_vs_cluster,
                    "skipped": findings.skipped,
                },
                indent=2,
            )
        )
    else:
        sections = (
            ("Scripts vs manifests", findings.scripts_vs_manifests),
            ("Docs vs manifests", findings.docs_vs_manifests),
            ("Docs vs cluster", findings.docs_vs_cluster),
            ("Pinned copies vs cluster", findings.pinned_vs_cluster),
        )
        if findings.total() == 0:
            print("No drift detected.")
        else:
            print(f"Drift detected ({findings.total()}):\n")
            for title, items in sections:
                if not items:
                    continue
                print(f"  {title}:")
                for item in sorted(set(items)):
                    print(f"    - {item}")
                print()
        for note in findings.skipped:
            print(f"  skipped: {note}")
        if findings.total():
            print(
                "\nDrift is advisory. Fix the claim or the reality, then re-run "
                "`just drift`."
            )

    if args.strict and findings.total():
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
