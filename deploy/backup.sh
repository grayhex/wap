#!/bin/sh
# Run in the checkout. Stop writers while copying the database and blobs together.
set -eu
umask 077
file=${1:-gprs-club-$(date -u +%Y%m%d-%H%M%S).tar.gz}
test ! -e "$file"
docker compose stop app
trap 'docker compose start app >&2' EXIT
docker compose run --rm --no-deps -T app tar -C /data -czf - . > "$file"
gzip -t "$file"
echo "$file"
