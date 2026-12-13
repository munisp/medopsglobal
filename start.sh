set -eu
export IQ_ACTION_POOL="${IQ_ACTION_POOL:-1}"
gunicorn --no-control-socket -b 127.0.0.1:8099 --timeout 55 --workers "${WEB_CONCURRENCY:-4}" --threads "${WEB_THREADS:-4}" --keep-alive 8 --backlog 8192 main:app &
api=$!
actions=""
if [ "$IQ_ACTION_POOL" = 1 ]; then
  gunicorn --no-control-socket -b 127.0.0.1:8098 --timeout 55 --workers "${IQ_ACTION_WORKERS:-2}" --threads 4 --keep-alive 8 --backlog 1024 main:app &
  actions=$!
fi
./gateway &
edge=$!
trap 'kill "$api" "$edge" ${actions:+"$actions"} 2>/dev/null || true' INT TERM EXIT
while kill -0 "$api" && kill -0 "$edge"; do
  if [ -n "$actions" ]; then kill -0 "$actions" || exit 1; fi
  sleep 2
done
exit 1
