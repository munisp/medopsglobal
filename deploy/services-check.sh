#!/usr/bin/env bash
set -euo pipefail
: "${KEYCLOAK_HOME:?select an isolated Keycloak distribution}"
tmp=$(mktemp -d)
pids=""
cleanup(){
 if [[ -n "$pids" ]]; then kill $pids 2>/dev/null || true; wait || true; fi
 rm -rf "$tmp"
}
trap cleanup EXIT
export FIXTURE_CLIENT=$(python -c 'import secrets;print(secrets.token_hex(32))')
export OIDC_ISSUER=http://127.0.0.1:18460/realms/medops-global-qa OPENSEARCH=http://127.0.0.1:19250
python - <<'PY'
import socket
for port in (18460,19250,19350):
    with socket.socket() as s:s.bind(("127.0.0.1",port))
PY
cp -r "$KEYCLOAK_HOME" "$tmp/kc"
mkdir -p "$tmp/kc/data/import"
python checks/realm.py >"$tmp/kc/data/import/medops-global-qa-realm.json"
JAVA_OPTS_APPEND="-Xmx512m -XX:ActiveProcessorCount=2" "$tmp/kc/bin/kc.sh" start-dev --http-host=127.0.0.1 --http-port=18460 --import-realm >"$tmp/kc.log" 2>&1 &
pids="$!"
OPENSEARCH_JAVA_OPTS="-Xms384m -Xmx384m -XX:ActiveProcessorCount=2" opensearch -Ediscovery.type=single-node -Enetwork.host=127.0.0.1 -Ehttp.port=19250 -Etransport.port=19350 -Epath.data="$tmp/data" -Epath.logs="$tmp/logs" >"$tmp/os.log" 2>&1 &
pids="$pids $!"
for _ in $(seq 1 100);do
 if curl -fs "$OIDC_ISSUER/.well-known/openid-configuration" >/dev/null && curl -fs "$OPENSEARCH/" >/dev/null;then break;fi
 for pid in $pids; do kill -0 "$pid" 2>/dev/null || exit 1; done
 sleep 1
done
env -i PATH="$PATH" HOME="$HOME" PYTHONPATH="$PWD" OIDC_ISSUER="$OIDC_ISSUER" FIXTURE_CLIENT="$FIXTURE_CLIENT" OPENSEARCH="$OPENSEARCH" DB="$tmp/app.db" COOKIE_KEY="$FIXTURE_CLIENT" OIDC_SECRET="$FIXTURE_CLIENT" PUBLIC_URL=https://localhost python checks/services.py
