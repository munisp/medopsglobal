#!/usr/bin/env bash
# Disposable synthetic-only fixture. No shared storage or public listener.
set -euo pipefail
cd "$(dirname "$0")/.."
prefix=medops-$(openssl rand -hex 8)
db=postgres:16-bookworm@sha256:cd0e9518bda5f2ea667ff84d22795d089720c883f288e215d97ce57437e8ef37
cache=valkey/valkey:8.1.11@sha256:8f836008e0986c36adf50da714c7060cf689dbb335f61fe077939d90fa650809
server=medplum/medplum-server:5.2.19@sha256:cf7c1f9aaa997f4bcdbf190e49b36966565b68e3bf95d699c0e3a6d19821d89d
cleanup() {
  docker rm -fv "$prefix-journal" >/dev/null 2>&1 || true
  for i in 1 2; do
    docker rm -fv "$prefix-api$i" "$prefix-db$i" "$prefix-cache$i" >/dev/null 2>&1 || true
    docker network rm "$prefix-$i" >/dev/null 2>&1 || true
  done
}
trap cleanup EXIT
MEDPLUM_DEFAULT_SUPER_ADMIN_CLIENT_ID=$(python -c 'import uuid;print(uuid.uuid4())')
MEDPLUM_DEFAULT_SUPER_ADMIN_CLIENT_SECRET=$(openssl rand -hex 24)
MEDPLUM_DEFAULT_SUPER_ADMIN_PASSWORD=$(openssl rand -hex 24)
export MEDPLUM_DEFAULT_SUPER_ADMIN_CLIENT_ID MEDPLUM_DEFAULT_SUPER_ADMIN_CLIENT_SECRET MEDPLUM_DEFAULT_SUPER_ADMIN_PASSWORD
for i in 1 2; do
  net="$prefix-$i"
  port="1850$i"
  docker network create "$net" >/dev/null
  POSTGRES_PASSWORD=$(openssl rand -hex 24)
  MEDPLUM_REDIS_PASSWORD=$(openssl rand -hex 24)
  export POSTGRES_PASSWORD MEDPLUM_DATABASE_PASSWORD="$POSTGRES_PASSWORD" MEDPLUM_REDIS_PASSWORD
  docker run -d --name "$prefix-db$i" --network "$net" --network-alias db \
    -e POSTGRES_USER=medplum -e POSTGRES_PASSWORD "$db" postgres -c 'default_transaction_isolation=repeatable read' >/dev/null
  docker run -d --name "$prefix-cache$i" --network "$net" --network-alias cache \
    "$cache" valkey-server --requirepass "$MEDPLUM_REDIS_PASSWORD" >/dev/null
  for attempt in {1..90}; do
    docker exec "$prefix-db$i" pg_isready -h 127.0.0.1 -U medplum >/dev/null && break
    sleep 1
  done
  docker run -d --name "$prefix-api$i" --network "$net" -p "127.0.0.1:$port:8103" \
    -e MEDPLUM_DEFAULT_SUPER_ADMIN_CLIENT_ID -e MEDPLUM_DEFAULT_SUPER_ADMIN_CLIENT_SECRET \
    -e MEDPLUM_DEFAULT_SUPER_ADMIN_PASSWORD -e MEDPLUM_PORT=8103 \
    -e MEDPLUM_BASE_URL="http://127.0.0.1:$port/" -e MEDPLUM_APP_BASE_URL=http://localhost:3000/ \
    -e MEDPLUM_STORAGE_BASE_URL="http://127.0.0.1:$port/storage/" -e MEDPLUM_BINARY_STORAGE=file:./binary/ \
    -e MEDPLUM_DATABASE_HOST=db -e MEDPLUM_DATABASE_PORT=5432 -e MEDPLUM_DATABASE_DBNAME=medplum \
    -e MEDPLUM_DATABASE_USERNAME=medplum -e MEDPLUM_DATABASE_PASSWORD -e MEDPLUM_SUPPORT_EMAIL=support@example.invalid \
    -e MEDPLUM_REDIS_HOST=cache -e MEDPLUM_REDIS_PORT=6379 -e MEDPLUM_REDIS_PASSWORD "$server" env >/dev/null
done
MEDPLUM_TEST_DB_PASSWORD=$(openssl rand -hex 24)
export MEDPLUM_TEST_DB_PASSWORD POSTGRES_PASSWORD="$MEDPLUM_TEST_DB_PASSWORD"
docker run -d --name "$prefix-journal" -p 127.0.0.1:15471:5432 -e POSTGRES_USER=fixture -e POSTGRES_PASSWORD "$db" >/dev/null
for port in 18501 18502; do
  curl -fsS --retry 90 --retry-delay 2 --retry-all-errors --max-time 5 "http://127.0.0.1:$port/healthcheck" >/dev/null
done
for attempt in {1..90}; do
  docker exec "$prefix-journal" pg_isready -h 127.0.0.1 -U fixture >/dev/null && break
  sleep 1
done
PYTHONPATH=. python checks/medplum_roundtrip.py
