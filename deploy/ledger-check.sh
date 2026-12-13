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
port=$(python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
tigerbeetle start --addresses="127.0.0.1:$port" --development "$d/0_0.tigerbeetle" &
pid=$!
python - "$port" "$pid" <<'CHECK'
import os, socket, sys, time
for _ in range(150):
    os.kill(int(sys.argv[2]),0)
    try:
        with socket.create_connection(("127.0.0.1",int(sys.argv[1])),timeout=.2):
            break
    except OSError:
        time.sleep(.1)
else:
    raise SystemExit("Disposable replica did not become ready")
CHECK
export TB_ADDRESSES="127.0.0.1:$port" TB_LEDGER=101 TB_CREATE_ACCOUNTS=yes TB_CLUSTER_ID=0
python - <<'PY'
from integrations import tb_batch
rows=[["fixture","invoice-1","Processor","Subscriptions",1400],["fixture","claim-1","RecoveryClearing","ClaimReceivables",8200],["fixture","reversal-1","ClaimReceivables","RecoveryClearing",8200]]
ids=tb_batch(rows)
assert ids==tb_batch(rows)==tb_batch(rows,"verify")
print("TigerBeetle replicated, replayed and verified")
# Route a practice recovery through the actual app outbox, then emulate lost acknowledgment.
import tempfile,os,uuid
assert not any(os.getenv(k) for k in ("DATABASE_URL","OIDC_ISSUER","PAYER_ENABLED","STRIPE_KEY","OPS_WEBHOOK","KAFKA","REDIS_URL","FLUVIO","DAPR_PORT","OPENSEARCH"))
with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(DB=tmp+"/fixture.db",MODE="demo")
    import main,integrations
    t=uuid.uuid4().hex
    s,_=main.change(t,"fixture")
    rid=s["items"][0]["id"]
    main.change(t,"actor","payment",dict(id=rid,ref="synthetic",amount="10.00"))
    assert integrations.publish()==1
    with main.db() as q:
        assert q("UPDATE fanout SET state='queued' WHERE tenant=? AND dest='tigerbeetle'",(t,)).rowcount==1
    assert integrations.publish()==1
    main.change(t,"reviewer","reverse",dict(id=rid,ref="synthetic",reason="test"))
    assert integrations.publish()==1 and integrations.publish()==0
    assert integrations.reconcile(main.db,t)==2
    print("PASS MedOps journal to replica, lost acknowledgment replay, reversal and readback")
PY
