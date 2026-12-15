#!/usr/bin/env bash

set -Eeuo pipefail
umask 077

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly STATE_DIR="${XDG_STATE_HOME:-${HOME:?}/.local/state}/cer-production"
readonly DATABASE_CONTAINER="${CER_DATABASE_CONTAINER:-cer-prod-db}"
readonly API_CONTAINER="${CER_API_CONTAINER:-cer-prod-api}"

mkdir -p "$STATE_DIR"
exec 9>"$STATE_DIR/deploy.lock"
echo "Waiting for any running CER production deployment to finish..."
flock 9

dump_file=""

cleanup() {
  if [[ -n "$dump_file" && "$dump_file" == "$STATE_DIR"/nightly-dump.* ]]; then
    rm -f -- "$dump_file"
  fi
}
trap cleanup EXIT

dump_file="$(mktemp "$STATE_DIR/nightly-dump.XXXXXX")"

echo "Dumping the CER production database from $DATABASE_CONTAINER..."
"$SCRIPT_DIR/dump-database.sh" "$DATABASE_CONTAINER" "$dump_file"

dump_size="$(stat --format=%s -- "$dump_file")"
dump_sha256="$(sha256sum -- "$dump_file" | awk '{ print $1 }')"

echo "Uploading the dump ($dump_size bytes, sha256 $dump_sha256) through $API_CONTAINER..."
docker exec -i "$API_CONTAINER" python manage.py upload_database_dump \
  --expected-size="$dump_size" \
  --expected-sha256="$dump_sha256" \
  - <"$dump_file"
echo "CER production database dump uploaded and marked complete."
