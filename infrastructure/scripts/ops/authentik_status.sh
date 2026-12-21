#!/usr/bin/env bash
# Print what Authentik holds, so a blueprint change can be checked after
# Flux has applied it: each mounted blueprint with its status and the time it
# was last applied, each application with its provider, and the providers
# the embedded outpost serves.
#
#   authentik_status.sh
#
# Read-only. It runs queries in the Authentik worker's Django shell, because
# the blueprint status is in Authentik's database and nowhere in the
# Kubernetes API. Times are UTC.
set -euo pipefail

export KUBECONFIG=${KUBECONFIG:-/home/al/.kube/config}

OUT=$(kubectl exec -n auth deploy/authentik-worker -- ak shell -c '
from authentik.blueprints.models import BlueprintInstance
from authentik.core.models import Application, Provider
from authentik.outposts.models import Outpost

for b in BlueprintInstance.objects.filter(path__startswith="mounted/").order_by("path"):
    print("ROW|blueprint|%s|%s|%s" % (b.path.rsplit("/", 1)[-1], b.status, b.last_applied.strftime("%Y-%m-%d %H:%M")))
for a in Application.objects.order_by("slug"):
    p = Provider.objects.filter(application=a).select_subclasses().first()
    print("ROW|application|%s|%s|%s" % (a.slug, type(p).__name__ if p else "none", p.name if p else ""))
for o in Outpost.objects.order_by("name"):
    for name in sorted(p.name for p in o.providers.all()):
        print("ROW|outpost|%s|%s|" % (o.name, name))
' 2>&1) || { echo "could not query Authentik through deploy/authentik-worker in namespace auth" >&2; echo "$OUT" | tail -5 >&2; exit 1; }

ROWS=$(echo "$OUT" | grep '^ROW|' || true)
[ -n "$ROWS" ] || { echo "Authentik answered without any rows" >&2; echo "$OUT" | tail -5 >&2; exit 1; }

section() {
  echo "$1"
  echo "$ROWS" | awk -F'|' -v kind="$2" '$2 == kind { line = sprintf("  %-28s %-18s %s", $3, $4, $5); sub(/ +$/, "", line); print line }'
  echo
}

section "Blueprints (file, status, last applied UTC)" blueprint
section "Applications (slug, provider type, provider name)" application
section "Outposts (outpost, provider)" outpost
