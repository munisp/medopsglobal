#!/usr/bin/env bash
# Run on an isolated Linux host with the binaries in docs/PRODUCTION.md.
set -eu
if [[ ${1:-} != --isolated ]]; then
 exec env -i FLINK_HOME="${FLINK_HOME:-}" FLINK_KAFKA_JAR="${FLINK_KAFKA_JAR:-}" HOME="$HOME" PATH="$PATH" KAFKA_HOME="${KAFKA_HOME:?set Kafka distribution directory}" bash "$0" --isolated
fi
python - <<'PY'
import socket
for port in (15437,17235,16382,19092,19093,13500):
    with socket.socket() as s: s.bind(('127.0.0.1',port))
PY
tmpdir=$(mktemp -d)
root=$tmpdir
pids=""
cleanup() {
 if [[ -n "$pids" ]]; then kill $pids 2>/dev/null || true; wait || true; fi
 rm -rf "$tmpdir"
}
trap cleanup EXIT
initdb -U fixture --no-locale -E UTF8 -D $tmpdir/postgres >/dev/null
postgres -D $tmpdir/postgres -p 15437 -h 127.0.0.1 -c "unix_socket_directories=" >$root/pg.log 2>&1 &
pids="$pids $!"
temporal server start-dev --headless --port 17235 >$root/temp.log 2>&1 &
pids="$pids $!"
redis-server --port 16382 --bind 127.0.0.1 --dir "$tmpdir" --save "" >$root/r.log 2>&1 &
pids="$pids $!"
k=$KAFKA_HOME
sed "s/localhost/127.0.0.1/g;s|://:|://127.0.0.1:|g;s/9092/19092/g;s/9093/19093/g;s|^log.dirs=.*|log.dirs=$tmpdir/broker|" $k/config/kraft/server.properties >$tmpdir/server.properties
export KAFKA_HEAP_OPTS="-Xmx384m -Xms128m"
$k/bin/kafka-storage.sh format -t "$($k/bin/kafka-storage.sh random-uuid)" -c $tmpdir/server.properties
$k/bin/kafka-server-start.sh $tmpdir/server.properties >$root/k.log 2>&1 &
pids="$pids $!"
export DATABASE_URL=postgresql://fixture@127.0.0.1:15437/postgres TEMPORAL=127.0.0.1:17235
for n in $(seq 1 35);do if grep -q 'Kafka Server started' $root/k.log;then break;fi;sleep 1;done
mkdir "$tmpdir/components"
cat > "$tmpdir/components/bus.yaml" <<EOF
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: bus
spec:
  type: pubsub.kafka
  version: v1
  metadata:
    - {name: brokers, value: "127.0.0.1:19092"}
    - {name: authType, value: "none"}
    - {name: disableTls, value: "true"}
    - {name: consumerGroup, value: "medops-global-test"}
EOF
DAPR_HOST_IP=127.0.0.1 daprd --app-id medops-global-outbox --dapr-http-port 13500 --resources-path "$tmpdir/components" >$root/dapr.log 2>&1 &
pids="$pids $!"
sleep 3
kill -0 $pids
python temporal_check.py
python - <<'PY'
import os,unittest
url=os.environ['DATABASE_URL']
import test_app,main
main.dsn=url
suite=unittest.defaultTestLoader.discover('.',pattern='test_*.py')
assert unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful()
PY
PYTHONPATH="$PWD" python checks/recovery.py
PYTHONPATH="$PWD" python checks/ledger_routing.py
export KAFKA=127.0.0.1:19092 REDIS_URL=redis://127.0.0.1:16382/0
python integration_check.py
if [[ -n "$FLINK_HOME" && -n "$FLINK_KAFKA_JAR" ]]; then
    python checks/flink.py
fi
