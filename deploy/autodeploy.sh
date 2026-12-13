#!/usr/bin/env bash
# Restricted SSH entrypoint for the GPRS club production checkout.
set -euo pipefail
umask 077

if [[ ! "${SSH_ORIGINAL_COMMAND:-}" =~ ^deploy\ ([0-9a-f]{40})$ ]]; then
    echo "Expected: deploy <tested commit SHA>" >&2
    exit 2
fi
target="${BASH_REMATCH[1]}"
cd /opt/gprs-club

state="$HOME/.local/state/gprsclub"
backups="$HOME/gprs-backups/auto"
mkdir -p "$state" "$backups"
exec 9>"$state/deploy.lock"
flock -w 600 9

test "$(git symbolic-ref --short HEAD)" = main
test -z "$(git status --porcelain --untracked-files=no)" || {
    echo "Tracked files are modified; refusing deployment" >&2
    exit 1
}
git fetch --no-tags origin main
latest=$(git rev-parse FETCH_HEAD)
if [[ "$target" != "$latest" ]]; then
    echo "Skipping $target: main is now $latest. No untested commit will be deployed."
    exit 0
fi
old=$(git rev-parse HEAD)
git merge-base --is-ancestor "$old" "$target" || {
    echo "Local checkout is not a fast-forward ancestor of target" >&2
    exit 1
}

# Keep the existing .env, Compose project name, profiles and data volumes.
test -f .env
git merge --ff-only "$target"
test "$(git rev-parse HEAD)" = "$target"
deploy/vds config --quiet

backup="$backups/before-$(date -u +%Y%m%d-%H%M%S)-${old:0:12}-${target:0:12}.tar.gz"
echo "Deploying $target (previous checkout $old)"
echo "Backup: $backup"
# Do not auto-restore a database after migrations; the backup stays available.
deploy/vds update "$backup"
python3 tests/vds_http.py
if deploy/vds ps --status running --services | grep -qx gateway; then
    deploy/vds wsp
fi
deploy/vds ps
printf '%s\n' "$target" > "$state/last-successful-sha"

# Keep five automatic backups; manual backups outside auto/ are untouched.
# Prune only after a successful update and smoke tests.
find "$backups" -maxdepth 1 -type f -name 'before-*.tar.gz' -printf '%f\n' |
    LC_ALL=C sort -r | tail -n +6 |
    while IFS= read -r name; do rm -- "$backups/$name"; done
echo "Deployment successful: $target"
