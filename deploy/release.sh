#!/bin/sh
# Run from the project root. Default action validates without changing a cluster.
set -eu
name=medops-global
: "${CONTEXT:?set the intended Kubernetes context}"
: "${IMAGE:?set the registry image with a sha256 digest}"
: "${HOST:?set the HTTPS host}"
echo "$IMAGE" | grep -Eq '^[a-zA-Z0-9._:/-]+@sha256:[a-f0-9]{64}$' || exit 2
echo "$HOST" | grep -Eq '^[a-z0-9.-]+\.[a-z]{2,}$' || exit 2
case "$HOST" in *.invalid) exit 2;; esac
test "$(kubectl config current-context)" = "$CONTEXT"
kube() { kubectl --context "$CONTEXT" -n "$name" "$@"; }
kube get secret "$name-runtime" "$name-tls" -o name >/dev/null
kube get ingressclass apisix >/dev/null
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
values=${VALUES:-chart/values.yaml}
profile=chart/values.yaml
if [ "${1:-validate}" = production ] || [ "${1:-validate}" = validate-production ]; then
 values=${VALUES:-deploy/production.yaml}
 if [ "$1" = production ]; then
   : "${ACCEPTANCE:?supply release evidence directory}"
   test "$PUBLIC_URL" = "https://$HOST"
   python commission.py "$ACCEPTANCE" --online
 fi
 profile=deploy/production.yaml
 kube get secret medops-global-kafka medops-global-fluvio -o name >/dev/null
fi
action=${1:-validate}
if [ "$action" = deploy ] || [ "$action" = production ]; then
  : "${COSIGN_IDENTITY:?set the approved release workflow identity}"
  command -v cosign >/dev/null
  cosign verify --certificate-identity "$COSIGN_IDENTITY" --certificate-oidc-issuer "${COSIGN_OIDC_ISSUER:-https://token.actions.githubusercontent.com}" "$IMAGE" >/dev/null
fi
set -- -f "$profile" -f "$values" --set-string image="$IMAGE" --set-string hostname="$HOST"
if [ "$profile" = deploy/production.yaml ]; then set -- "$@" --set production=true; fi
helm lint chart "$@"
helm template "$name" chart --namespace "$name" "$@" >"$tmp"
kube apply --dry-run=server -f "$tmp"
if [ "$action" = deploy ] || [ "$action" = production ]; then
 helm upgrade --install "$name" chart "$@" --namespace "$name" --kube-context "$CONTEXT" --atomic --wait --timeout 12m
 for resource in $(kube get deployment -l app="$name" -o name); do kube rollout status "$resource" --timeout=2m; done
 curl --fail --max-time 10 "https://$HOST/ready"
fi
