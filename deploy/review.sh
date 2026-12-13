#!/usr/bin/env bash
# Run against an isolated candidate before admitting paying tenants.
set -euo pipefail
: "${CONTEXT:?}" "${IMAGE:?}" "${PUBLIC_URL:?}" "${EVIDENCE_DIR:?}"
test "$(kubectl config current-context)" = "$CONTEXT"
[[ "$PUBLIC_URL" == https://* ]]
for role in api worker outbox consumer; do
  k=(kubectl --context "$CONTEXT" -n medops-global)
  "${k[@]}" rollout status "deployment/medops-global-$role" --timeout=2m
  test "$("${k[@]}" get deployment "medops-global-$role" -o "jsonpath={.spec.template.spec.containers[?(@.name=='$role')].image}")" = "$IMAGE"
  replicas=$("${k[@]}" get deployment "medops-global-$role" -o 'jsonpath={.status.readyReplicas}')
  [[ "$replicas" =~ ^[1-9][0-9]*$ ]]
done
test "$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' --max-time 10 "${PUBLIC_URL%/}/ready")" = 200
python commission.py "$EVIDENCE_DIR" --online
