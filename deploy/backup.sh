#!/bin/sh
# Called from the project root. COMPOSE_FILE selects standalone or VDS.
set -eu
umask 077
file=${1:-gprs-club-$(date -u +%Y%m%d-%H%M%S).tar.gz}
test ! -e "$file" || { echo "Архив уже существует" >&2; exit 1; }
running=$(docker compose ps --status running -q app)
tmp=$(mktemp "$file.part.XXXXXX")
cleanup() {
    rm -f "$tmp"
    if [ -n "$running" ]; then docker compose start app >&2; fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
if [ -n "$running" ]; then docker compose stop app >&2; fi
docker compose run --rm --no-deps -T app sh -ec '
    python -c "$1" backup
    exec tar -C /data -czf - .
' sh "$(cat deploy/volume.py)" > "$tmp"
gzip -t "$tmp"
ln "$tmp" "$file"
echo "$file"
