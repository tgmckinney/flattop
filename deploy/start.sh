#!/bin/sh
# Start the server. With a backup bucket (or a test config), run it under Litestream.
set -eu
if [ -z "${BUCKET_NAME:-}" ] && [ -z "${LITESTREAM_CONFIG:-}" ]; then
  echo "start: no backup bucket is set. The server starts without backup."
  exec flattop-server
fi
config="${LITESTREAM_CONFIG:-/etc/litestream.yml}"
# Restore only when the database file is missing and a backup exists.
litestream restore -config "$config" -if-db-not-exists -if-replica-exists "$FLATTOP_DB"
exec litestream replicate -config "$config" -exec flattop-server
