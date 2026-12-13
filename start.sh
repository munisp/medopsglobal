set -eu
gunicorn --no-control-socket -b 127.0.0.1:8099 --timeout 55 --workers 2 main:app &
api=$!
./gateway &
edge=$!
trap 'kill "$api" "$edge" 2>/dev/null || true' INT TERM EXIT
while kill -0 "$api" && kill -0 "$edge"; do sleep 2; done
exit 1
