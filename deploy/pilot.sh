#!/bin/sh
# Server dry-run by default. Only a deliberate install argument modifies a pilot.
set -eu
pilot=${1:-}
action=${2:-validate}
case "$pilot" in stedi|partner|plan) ;; *) exit 2;; esac
case "$action" in validate|install) ;; *) exit 2;; esac
: "${CONTEXT:?select cluster}" "${BASE_DOMAIN:?supply test base domain}" "${IMAGE:?pin the container digest}"
echo "$IMAGE" | grep -Eq '^[a-zA-Z0-9._:/-]+@sha256:[a-f0-9]{64}$' || exit 2
echo "$BASE_DOMAIN" | grep -Eq '^[a-z0-9.-]+\.[a-z]{2,}$' || exit 2
ns=medops-pilot-$pilot
host="$ns.$BASE_DOMAIN"
kube() { kubectl --context "$CONTEXT" -n "$ns" "$@"; }
kube get secret medops-global-runtime medops-global-kafka medops-global-tls -o name >/dev/null
kube get configmap medops-iq-approval -o name >/dev/null
set -- --namespace "$ns" -f "deploy/pilots/$pilot.yaml" --set-string image="$IMAGE" --set-string hostname="$host"
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
helm template medops-global chart "$@" >"$tmp"
kube apply --dry-run=server -f "$tmp"
if [ "$action" = install ]; then
 helm upgrade --install medops-global chart "$@" --kube-context "$CONTEXT" --atomic --wait --timeout 12m
 curl --fail --max-time 10 "https://$host/ready"
fi
