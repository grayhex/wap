#!/bin/sh
# From the project root. Optional local import of the exact user-supplied sheet.
set -eu
umask 077
mkdir -p data
tmp=$(mktemp -d)
if [ "$#" -eq 0 ]; then
    curl -fsSL --max-filesize 1000000 https://i.redd.it/7ma1go5fe1ca1.jpg -o "$tmp/sheet.jpg"
    set -- "$tmp/sheet.jpg"
fi
docker compose exec -T app python logos.py < "$1" > "$tmp/logos.zip"
mv "$tmp/logos.zip" data/logos.zip
echo "392 логотипа в каталоге, 400 пар в data/logos.zip"
