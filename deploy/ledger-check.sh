#!/bin/sh
# Disposable replica only. Run from repository root with matching 0.18.1 binary and SDK.
set -eu
d=$(mktemp -d)
pid=""
cleanup() {
 if [ -n "$pid" ]; then kill "$pid" 2>/dev/null || true; wait "$pid" || true; fi
 rm -rf "$d"
}
trap cleanup EXIT
tigerbeetle format --cluster=0 --replica=0 --replica-count=1 --development "$d/0_0.tigerbeetle"
tigerbeetle start --addresses=127.0.0.1:0 --development "$d/0_0.tigerbeetle" >"$d/address" &
pid=$!
for n in $(seq 1 100); do
 kill -0 "$pid"
 if grep -Eq '^(127\.0\.0\.1:)?[0-9]+$' "$d/address"; then break; fi
 sleep .1
done
port=$(head -1 "$d/address" | sed 's/^127\.0\.0\.1://')
echo "$port" | grep -Eq '^[0-9]+$'
export TB_ADDRESSES="127.0.0.1:$port" TB_LEDGER=101 TB_CREATE_ACCOUNTS=yes TB_CLUSTER_ID=0
python - <<'PY'
from integrations import tb_batch
rows=[["fixture","invoice-1","Processor","Subscriptions",1400],["fixture","claim-1","RecoveryClearing","ClaimReceivables",8200],["fixture","reversal-1","ClaimReceivables","RecoveryClearing",8200]]
ids=tb_batch(rows)
assert ids==tb_batch(rows)==tb_batch(rows,"verify")
print("TigerBeetle replicated, replayed and verified")
PY
