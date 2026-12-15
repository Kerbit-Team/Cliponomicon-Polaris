#!/usr/bin/env bash
# The database tests on real servers: MySQL, MariaDB and PostgreSQL (B-096). Called by `./run engines [motor…]`.
# Everything runs in containers of its own, removed at the end: it does not touch the development stack. The
# tests run in the Polaris image, because it has the dump programs of the three engines.
set -euo pipefail

cd "$(dirname "$0")/.."

RUN_ID="polaris_engines_$$"
PASSWORD='eng:i@n/e%#1'  # with what a URL, an options file or a password file must escape
URL_PASSWORD='eng%3Ai%40n%2Fe%25%231'
ENGINES=("$@")
((${#ENGINES[@]})) || ENGINES=(mysql mariadb postgres)

cleanup() {
  docker rm -f "${RUN_ID}_db" >/dev/null 2>&1 || true
  docker network rm "$RUN_ID" >/dev/null 2>&1 || true
}
trap cleanup EXIT

start() {
  docker run -d --name "${RUN_ID}_db" --network "$RUN_ID" --network-alias db "$@" >/dev/null
}

wait_until() {
  for _ in $(seq 90); do
    docker exec "${RUN_ID}_db" "$@" >/dev/null 2>&1 && return 0
    sleep 1
  done
  docker logs --tail 30 "${RUN_ID}_db" >&2
  echo "engines: la base no arranca." >&2
  return 1
}

start_engine() {
  case "$1" in
    mysql)
      start --tmpfs /var/lib/mysql -e MYSQL_DATABASE=polaris -e MYSQL_USER=polaris -e MYSQL_PASSWORD="$PASSWORD" \
        -e MYSQL_ROOT_PASSWORD="$PASSWORD" mysql:8.4
      wait_until mysql -h 127.0.0.1 -upolaris -p"$PASSWORD" -e "SELECT 1" polaris
      URL="mysql+pymysql://polaris:$URL_PASSWORD@db:3306/polaris"
      ;;
    mariadb)
      start --tmpfs /var/lib/mysql -e MARIADB_DATABASE=polaris -e MARIADB_USER=polaris -e MARIADB_PASSWORD="$PASSWORD" \
        -e MARIADB_ROOT_PASSWORD="$PASSWORD" mariadb:11.8
      wait_until mariadb -h 127.0.0.1 -upolaris -p"$PASSWORD" -e "SELECT 1" polaris
      URL="mariadb+pymysql://polaris:$URL_PASSWORD@db:3306/polaris"
      ;;
    postgres)
      start --tmpfs /var/lib/postgresql/data -e POSTGRES_PASSWORD="$PASSWORD" postgres:17-alpine
      wait_until pg_isready -h 127.0.0.1 -U postgres
      # A user without privileges that owns its database, as in a real installation.
      docker exec "${RUN_ID}_db" psql -q -U postgres -c "CREATE ROLE polaris LOGIN PASSWORD '$PASSWORD'" \
        -c "CREATE DATABASE polaris OWNER polaris"
      URL="postgresql+psycopg://polaris:$URL_PASSWORD@db:5432/polaris"
      ;;
    *)
      echo "engines: motor desconocido «$1» (mysql, mariadb o postgres)." >&2
      return 1
      ;;
  esac
}

echo "engines: preparando la imagen…"
docker build -q -t polaris-engines . >/dev/null
docker build -q -t polaris-engines-tests -f - requirements >/dev/null <<'DOCKERFILE'
FROM polaris-engines
COPY . /tmp/requirements
RUN pip install --no-cache-dir -q -r /tmp/requirements/dev.txt
DOCKERFILE

failed=()
for name in "${ENGINES[@]}"; do
  echo "engines: $name"
  docker network create "$RUN_ID" >/dev/null
  start_engine "$name"
  # DATABASE_URL too: the migrations use it. The repository is mounted read-only.
  docker run --rm --network "$RUN_ID" --security-opt label=disable -v "$PWD:/app:ro" \
    -e ENGINE_TESTS_URL="$URL" -e DATABASE_URL="$URL" -e SECRET_KEY=test polaris-engines-tests \
    python -m pytest -q -p no:cacheprovider ${ENGINES_PYTEST_ARGS:-} \
    tests/db tests/integration/test_database_engines.py || failed+=("$name")
  cleanup
done

if ((${#failed[@]})); then
  echo "engines: fallan ${failed[*]}" >&2
  exit 1
fi
echo "engines: todo en verde (${ENGINES[*]})"
