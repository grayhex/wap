#!/bin/sh
set -eu
file=${1:?Укажите архив .tar.gz}
running=$(docker compose ps --status running -q app)
test -z "$running" || { echo "Сначала остановите app" >&2; exit 1; }
gzip -t "$file"
docker compose run --rm --no-deps -T app python -c "$(cat deploy/volume.py)" restore < "$file"
echo "SQLite, файлы и миниатюры проверены"
