"""Readiness decisions shared by validation, drift and live probes."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from cluster_inventory import EMPTY_SERVICES, ROOTS, WORKLOADS
from kube_read import ReadError, kubectl


@dataclass
class Check:
    check: str
    status: str
    message: str


def key(item):
    meta = item["metadata"]
    return f"{meta['namespace']}/{meta['name']}"


def condition(item, name="Ready"):
    return next((c for c in item.get("status", {}).get("conditions", []) if c["type"] == name), {})


def ready_checks(snapshot, resource):
    records = snapshot.get(resource)
    if not records:
        yield Check(resource, "fail", "none found")
    for item in records:
        name = item["metadata"]["name"] if resource == "nodes" else key(item)
        state = condition(item).get("status", "Unknown")
        yield Check(f"{resource}/{name}", "pass" if state == "True" else "fail", f"Ready={state}")


def counts(item):
    status = item.get("status", {})
    if item["kind"] == "DaemonSet":
        return status.get("desiredNumberScheduled", 0), status.get("numberReady", 0)
    return item["spec"].get("replicas", 1), status.get("readyReplicas", 0)


def outdated(item):
    generation = item["metadata"].get("generation")
    return generation is not None and item.get("status", {}).get("observedGeneration") != generation


def inactive(workload, obj):
    return workload.tier == "Optional" and counts(obj) == (0, 0) and not outdated(obj)


def rollout_pending(obj):
    desired, ready = counts(obj)
    updated = "updatedNumberScheduled" if obj["kind"] == "DaemonSet" else "updatedReplicas"
    status = obj.get("status", {})
    return (
        ready != desired
        or outdated(obj)
        or status.get(updated, 0) != desired
        or status.get("replicas", desired) != desired
    )


def workload_checks(snapshot, inventory=WORKLOADS):
    for kind in sorted({w.kind for w in inventory}):
        try:
            live = {key(obj): obj for obj in snapshot.get(kind)}
        except ReadError as exc:
            yield Check(kind, "unknown", str(exc))
            continue
        for w in inventory:
            if w.kind != kind:
                continue
            ref = f"{kind}/{w.key}"
            if w.key not in live:
                yield Check(ref, "fail", "missing workload")
                continue
            obj = live[w.key]
            desired, ready = counts(obj)
            message = f"{ready}/{desired} ready"
            if inactive(w, obj):
                yield Check(ref, "skip", "intentionally inactive")
            elif not desired or not ready:
                yield Check(ref, "fail", message)
            elif rollout_pending(obj):
                yield Check(ref, "warn", message + ", rollout pending")
            else:
                yield Check(ref, "pass", message)


def endpoint_checks(snapshot, inventory=WORKLOADS):
    services = {key(s) for s in snapshot.get("services") if s["spec"].get("type") != "ExternalName"}
    expected = {f"{w.namespace}/{w.service}" for w in inventory if w.service}
    exempt = EMPTY_SERVICES.copy()
    for w in inventory:
        if w.tier == "Optional" and w.service:
            owner = next((o for o in snapshot.get(w.kind) if key(o) == w.key), None)
            if owner and inactive(w, owner):
                exempt.add(f"{w.namespace}/{w.service}")
    backends = Counter()
    for obj in snapshot.get("endpointslices.discovery.k8s.io"):
        meta = obj["metadata"]
        name = meta.get("labels", {}).get("kubernetes.io/service-name")
        for endpoint in obj.get("endpoints") or []:
            conditions = endpoint.get("conditions", {})
            if (
                endpoint.get("addresses")
                and conditions.get("ready") is True
                and not conditions.get("terminating")
            ):
                backends[f"{meta['namespace']}/{name}"] += 1
    for service in sorted(expected | services):
        ref = f"Service/{service}"
        if service not in services:
            yield Check(ref, "fail", "missing Service")
        elif backends[service]:
            yield Check(ref, "pass", f"{backends[service]} ready backends")
        elif service in exempt:
            yield Check(ref, "skip", "intentionally inactive")
        else:
            yield Check(ref, "fail", "no ready non-terminating EndpointSlice backend")


def owner_uid(obj):
    return next(
        (o.get("uid") for o in obj["metadata"].get("ownerReferences", []) if o.get("controller")),
        None,
    )


def pod_checks(snapshot):
    # Follow controller UIDs, never name prefixes. A recreated controller is a different owner.
    owners = {
        o["metadata"]["uid"]: o
        for kind in ("Deployment", "StatefulSet", "DaemonSet")
        for o in snapshot.get(kind)
    }
    parents = {rs["metadata"]["uid"]: owner_uid(rs) for rs in snapshot.get("replicasets")}
    active = Counter()
    problems = []
    for pod in snapshot.get("pods"):
        status = pod.get("status", {})
        phase = status.get("phase", "Unknown")
        if phase == "Succeeded":
            continue
        uid = owner_uid(pod)
        owner = parents.get(uid, uid)
        issues = []
        for container in status.get("containerStatuses", []):
            state = container.get("state", {})
            if state.get("waiting") or state.get("terminated", {}).get("exitCode", 0) != 0:
                details = state.get("waiting") or state["terminated"]
                issues.append(details.get("reason", "container unavailable"))
            elif container.get("ready") is False:
                issues.append("container not Ready")
        if phase == "Running" and not issues and condition(pod).get("status") == "True":
            if not pod["metadata"].get("deletionTimestamp"):
                active[owner] += 1
            continue
        problems.append((owner, pod, phase, issues))

    for uid, pod, phase, issues in problems:
        ref = f"Pod/{key(pod)}"
        reason = pod.get("status", {}).get("reason") or ", ".join(issues) or phase + " not Ready"
        controller = owners.get(uid)
        if controller:
            desired, ready = counts(controller)
            if (
                phase == "Failed"
                and desired
                and min(ready, active[uid]) >= desired
                and not outdated(controller)
            ):
                yield Check(
                    ref,
                    "skip",
                    f"historical {reason}, {key(controller)} has {ready}/{desired} ready",
                )
                continue
            if phase in ("Pending", "Running") and 0 < ready < desired:
                yield Check(ref, "warn", reason + ", partial availability")
                continue
        yield Check(ref, "fail", reason)


def flux_state(obj):
    ready = condition(obj)
    if obj["spec"].get("suspend"):
        return "fail", "suspended"
    for name in ("Stalled", "Remediated", "Released"):
        c = condition(obj, name)
        if c.get("status") == ("True" if name == "Stalled" else "False"):
            return "fail", c.get("reason", name)
    if outdated(obj) or condition(obj, "Reconciling").get("status") == "True":
        return "fail", "rollout pending"
    if ready.get("status") != "True":
        return "fail", ready.get("reason", "Ready=" + ready.get("status", "Unknown"))
    return "pass", "Ready"


def flux_checks(snapshot, details=False):
    roots = {key(o): o for o in snapshot.get("kustomizations.kustomize.toolkit.fluxcd.io")}
    for missing in sorted({f"flux-system/{n}" for n in ROOTS} - roots.keys()):
        yield Check(f"Kustomization/{missing}", "fail", "missing root")
    revisions = defaultdict(set)
    expected = set()
    for ref, obj in roots.items():
        spec = obj["spec"]
        namespace = obj["metadata"]["namespace"]
        status = obj.get("status", {})
        revision = status.get("lastAppliedRevision")
        source = spec.get("sourceRef", {})
        state, message = flux_state(obj)
        if not revision or not source.get("name") or not source.get("kind"):
            state, message = "fail", message + ", missing applied revision or source"
        else:
            group = (source["kind"], source.get("namespace", namespace), source["name"])
            revisions[group].add(revision)
        yield Check(f"Kustomization/{ref}", state, f"{message}, applied {revision or 'unknown'}")
        for entry in status.get("inventory", {}).get("entries", []):
            if entry["id"].endswith("_helm.toolkit.fluxcd.io_HelmRelease"):
                expected.add("/".join(entry["id"].split("_")[:2]))
        for dep in spec.get("dependsOn", []):
            name = f"{dep.get('namespace', namespace)}/{dep['name']}"
            state, message = flux_state(roots[name]) if name in roots else ("fail", "missing")
            yield Check(f"{ref} depends on {name}", state, message)
    for group, revs in revisions.items():
        if len(revs) > 1:
            yield Check("/".join(group), "fail", "mixed revisions " + ", ".join(sorted(revs)))

    releases = {key(o): o for o in snapshot.get("helmreleases.helm.toolkit.fluxcd.io")}
    if not releases:
        yield Check("HelmReleases", "fail", "none found")
    for missing in sorted(expected - releases.keys()):
        yield Check(f"HelmRelease/{missing}", "fail", "missing managed release")
    for ref, obj in releases.items():
        state, message = flux_state(obj)
        yield Check(f"HelmRelease/{ref}", state, message)
    if details:
        yield from flux_details(snapshot, roots, releases)


def flux_details(snapshot, roots, releases):
    resources = {"HelmRelease": releases, "Kustomization": roots}
    checked = set()
    for ref, obj in roots.items():
        spec = obj["spec"]
        ns = obj["metadata"]["namespace"]
        decrypt = spec.get("decryption", {})
        secret = decrypt.get("secretRef", {}).get("name")
        if decrypt.get("provider") == "sops" and secret and (ns, secret) not in checked:
            checked.add((ns, secret))
            label = f"SOPS/{ns}/{secret}"
            try:
                # Metadata only, never request Secret JSON.
                found = kubectl(
                    "get", "secret", secret, "-n", ns, "--ignore-not-found", "-o", "name"
                )
                yield Check(label, "pass" if found else "fail", "present" if found else "missing")
            except ReadError as exc:
                yield Check(label, "unknown", str(exc))
        for health in spec.get("healthChecks", []):
            kind = health["kind"]
            target = f"{health.get('namespace', ns)}/{health['name']}"
            label = f"{ref} checks {kind}/{target}"
            if kind not in resources:
                if kind not in {"Job", "Deployment", "StatefulSet", "DaemonSet", "Certificate"}:
                    yield Check(label, "unknown", "unsupported health check kind")
                    continue
                resources[kind] = {key(o): o for o in snapshot.get(kind)}
            obj = resources[kind].get(target)
            if not obj:
                yield Check(label, "fail", "missing")
            elif kind in ("HelmRelease", "Kustomization"):
                yield Check(label, *flux_state(obj))
            else:
                if kind in ("Deployment", "StatefulSet", "DaemonSet"):
                    ok = not rollout_pending(obj)
                else:
                    ok = (
                        condition(obj, "Complete" if kind == "Job" else "Ready").get("status")
                        == "True"
                    )
                yield Check(label, "pass" if ok else "fail", "ready" if ok else "pending")


def prometheus_ready():
    # Use the existing in-cluster path from Grafana, independent of public auth.
    try:
        code = kubectl(
            "-n",
            "monitoring",
            "exec",
            "deploy/grafana",
            "-c",
            "grafana",
            "--",
            "curl",
            "-sS",
            "--max-time",
            "8",
            "-o",
            "/dev/null",
            "-w",
            "%{http_code}",
            "http://prometheus-server.monitoring.svc/-/ready",
        )
        yield Check(
            "prometheus/-/ready", "pass" if code == "200" else "fail", f"internal HTTP {code}"
        )
    except ReadError:
        yield Check("prometheus/-/ready", "unknown", "internal probe via Grafana unavailable")
