#!/usr/bin/env bash

set -Eeuo pipefail
umask 077

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <postgres-container> <output-file>" >&2
  exit 2
fi

readonly CONTAINER="$1"
readonly OUTPUT_FILE="$2"
readonly PARTIAL_FILE="$OUTPUT_FILE.partial"

cleanup() {
  rm -f -- "$PARTIAL_FILE"
}
trap cleanup EXIT

docker exec "$CONTAINER" sh -c \
  'exec pg_dump --format=custom --username="$POSTGRES_USER" "$POSTGRES_DB"' \
  >"$PARTIAL_FILE"

if [[ ! -s "$PARTIAL_FILE" ]]; then
  echo "pg_dump in $CONTAINER produced an empty dump." >&2
  exit 1
fi

mv -- "$PARTIAL_FILE" "$OUTPUT_FILE"
