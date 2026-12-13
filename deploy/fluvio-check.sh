#!/usr/bin/env bash
# Standalone disposable host with unused Fluvio ports only.
set -eu
d=$(mktemp -d)
export PYTHONPATH="$(python -m site --user-site):$PWD:${PYTHONPATH:-}"
python -c 'import socket; [socket.socket().bind(("127.0.0.1",port)) for port in (9003,9004)]'
export HOME=$d
mkdir -p "$HOME/.fluvio/bin"
ln -s "$(command -v fluvio-run)" "$HOME/.fluvio/bin/fluvio-run"
trap 'fluvio cluster shutdown >/dev/null 2>&1 || true; rm -rf "$d"' EXIT
fluvio cluster start --local --sc-pub-addr 127.0.0.1:9003 --sc-priv-addr 127.0.0.1:9004
fluvio topic create medops-global
python - <<'PY'
import integrations,subprocess,json,uuid
msg=dict(workspace="synthetic",rev=1,action="new",at="fixture",id=uuid.uuid4().hex)
integrations.Sinks().send("fluvio",msg)
data=subprocess.check_output(["fluvio","consume","medops-global","-B","-d","--disable-progressbar"],timeout=20)
assert json.loads(data)==msg
print("PASS Fluvio publish and consume")
PY
