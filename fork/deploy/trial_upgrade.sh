#!/usr/bin/env bash
# Try a release's migrations on a throwaway copy of a real database dump (docs/fork/DEPLOY.md, "Trial on a copy").
# Run on the machine that holds the dump. It reads the dump file and nothing else: no live container, volume or
# database is touched, the copy sits on a network with no way out, and everything it starts is removed at the end.
# The output names your workspaces and categories and holds amounts: keep it private.
# Usage: trial_upgrade.sh <dump file> <version> [refund_rule_review.sql]
set -euo pipefail
dump="${1:?dump file}"; version="${2:?version, e.g. v0.28.0-custom.1}"; review="${3:-}"
image="${TRIAL_IMAGE:-ghcr.io/delarosa1312/securo-backend:$version}"
[[ -r $dump ]] || { echo "STOP: cannot read $dump" >&2; exit 1; }
[[ -z $review || -r $review ]] || { echo "STOP: cannot read $review" >&2; exit 1; }
name="securo-trial-$$"
work="$(mktemp -d)"
cleanup() { docker rm -fv "$name-db" "$name-migrate" >/dev/null 2>&1 || true; docker network rm "$name" >/dev/null 2>&1 || true; rm -rf "$work"; }
trap cleanup EXIT

need=$(( $(stat -c %s "$dump") / 1024 * 15 + 1048576 ))  # the dump is compressed; about 15 times its size, plus 1 GiB
free=$(df -Pk "$(docker info -f '{{.DockerRootDir}}')" 2>/dev/null | awk 'NR==2{print $4}' || true)
echo "free disk for Docker: $(( ${free:-0} / 1048576 )) GiB (wanted: $(( need / 1048576 )) GiB)"
[[ -z $free || $free -gt $need ]] || { echo "STOP: not enough free disk" >&2; exit 1; }

docker pull -q "$image" >/dev/null 2>&1 || docker image inspect "$image" >/dev/null
docker network create --internal "$name" >/dev/null
docker run -d --name "$name-db" --network "$name" --memory 1g -e POSTGRES_PASSWORD=trial -e POSTGRES_DB=securo \
  pgvector/pgvector:pg16 >/dev/null
ready=""
for _ in $(seq 60); do  # over TCP: the image's first start answers only on its socket
  if docker exec "$name-db" psql -h 127.0.0.1 -U postgres -d securo -c 'select 1' >/dev/null 2>&1; then ready=1; break; fi
  sleep 1
done
[[ -n $ready ]] || { echo "STOP: the throwaway database did not start" >&2; exit 1; }
sql() { docker exec -i "$name-db" psql -U postgres -d securo -v ON_ERROR_STOP=1 -At "$@"; }
docker exec -i "$name-db" pg_restore -U postgres -d securo --no-owner --no-acl --exit-on-error <"$dump"
echo "copy restored; revisions: $(sql -c "select string_agg(version_num, ' ' order by version_num) from alembic_version")"

# One line per column of every table that exists now, so the same columns are compared after the upgrade.
sql -c "select c.table_name || ' ' || c.column_name from information_schema.columns c join information_schema.tables t using (table_schema, table_name) where c.table_schema = 'public' and t.table_type = 'BASE TABLE' and c.table_name <> 'alembic_version' order by 1" >"$work/columns"
prints() {
  while read -r table column; do
    printf "select '%s.%s', count(*), md5(coalesce(string_agg(h, '' order by h), '')) from (select md5(coalesce(\"%s\"::text, chr(1)) || k) h from (select \"%s\", %s k from \"%s\") r) s;\n" \
      "$table" "$column" "$column" "$column" "$(key_of "$table")" "$table"
  done <"$work/columns" | sql
}
# Rows are matched by id where a table has one, so a value moved from one row to another shows too.
key_of() { if grep -qx "$1 id" "$work/columns"; then echo '"id"::text'; else echo "''::text"; fi; }
prints >"$work/before"
sql -c "select 'stopped detected patterns: ' || count(*) from suppressed_detected_patterns" 2>/dev/null || true
if [[ -n $review ]]; then docker exec -i "$name-db" psql -U postgres -d securo <"$review"; fi

start=$SECONDS
docker run --name "$name-migrate" --network "$name" --memory 1g -e DATABASE_URL="postgresql+asyncpg://postgres:trial@$name-db:5432/securo" \
  "$image" alembic upgrade heads >"$work/migrate" 2>&1 || { tail -20 "$work/migrate"; echo "TRIAL FAILED: do not deploy" >&2; exit 1; }
echo "migrations run: $(grep -c 'Running upgrade' "$work/migrate" || true), in $(( SECONDS - start )) s"
echo "revisions now: $(sql -c "select string_agg(version_num, ' ' order by version_num) from alembic_version")"
prints >"$work/after"
echo "table columns compared: $(wc -l <"$work/before"); changed:"
diff "$work/before" "$work/after" | sed -n 's/^> \([^|]*\)|\([0-9]*\)|.*/  \1 (\2 rows)/p' || true
rows() { sed 's/\.[^|]*|/|/; s/|[^|]*$//' "$1" | sort -u; }
if diff <(rows "$work/before") <(rows "$work/after") >"$work/rows"; then echo "TRIAL OK: every table kept its number of rows"
else echo "ROW COUNTS CHANGED (before <, after >): check before deploying"; cat "$work/rows"; exit 1; fi
