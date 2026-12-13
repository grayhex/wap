#!/bin/sh
# Run in the checkout. Mount just the input directory, never the host filesystem.
set -eu
folder=$(realpath "${1:?Укажите папку книг}")
test -d "$folder" && test "$folder" != "/" || exit 1
docker compose run --rm --no-deps -T -v "$folder:/incoming:ro" app python books.py /incoming
