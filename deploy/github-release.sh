#!/usr/bin/env bash
# Install as a root-owned file. Keep the source checkout and application data separate.
set -Eeuo pipefail
umask 022

repo=/opt/ai-packaging-studio-repo
live=/opt/ai-packaging-studio
releases=/opt/ai-packaging-studio-releases
data=/var/lib/ai-packaging-studio
service=ai-packaging.service
source_url=https://github.com/BruceLiu3385/package-design-online.git
build_user=packaging-build
node=/opt/ai-packaging-toolchain/node/bin
wheels=/opt/ai-packaging-toolchain/wheels
state=/var/lib/ai-packaging-release

if [[ "$EUID" != 0 || $# -gt 1 || ( $# == 1 && "$1" != --check ) ]]; then
  echo 'Usage: sudo packaging-release [--check]' >&2
  exit 2
fi

install -d -m 0700 "$state"
exec 9>"$state/lock"
flock -n 9 || { echo 'Another packaging release is running.' >&2; exit 1; }
[[ "$(git -C "$repo" remote get-url origin)" == "$source_url" ]]
[[ "$(git -C "$repo" branch --show-current)" == main ]]
[[ -z "$(git -C "$repo" status --porcelain)" ]]
GIT_TERMINAL_PROMPT=0 git -C "$repo" pull --ff-only origin main
revision=$(git -C "$repo" rev-parse HEAD)
if [[ "$revision" != "$(git -C "$repo" rev-parse origin/main)" ]]; then
  echo 'Server checkout includes commits outside origin/main.' >&2
  exit 1
fi
printf 'GitHub main: %s\n' "$revision"

if [[ "${1:-}" != --check && -r "$state/deployed" && "$(cat "$state/deployed")" == "$revision" ]]; then
  curl -fsS --max-time 10 http://127.0.0.1:8876/api/health
  echo
  echo 'This commit is already deployed.'
  exit 0
fi

stamp="$(date +%Y%m%d-%H%M%S)-${revision:0:12}"
install -d -m 0755 "$releases"
stage=$(mktemp -d "$releases/$stamp-XXXXXX")
chown "$build_user:$build_user" "$stage"
chmod 0755 "$stage"
git -C "$repo" archive "$revision" | runuser -u "$build_user" -- tar -xf - -C "$stage"

runuser -u "$build_user" -- env -i PATH="$node:/usr/bin:/bin" HOME=/var/cache/ai-packaging-build RELEASE="$stage" WHEELS="$wheels" bash -e -c '
  cd "$RELEASE"
  python3 -m venv .venv
  if ! .venv/bin/python -m pip --disable-pip-version-check install --no-index --find-links "$WHEELS" -r requirements.txt; then
    .venv/bin/python -m pip --disable-pip-version-check --timeout 45 --retries 3 install --find-links "$WHEELS" -r requirements.txt
  fi
  .venv/bin/python -m pip check
  .venv/bin/python -m unittest discover -s tests
  cd web
  npm ci --no-audit --no-fund
  npm test
  npm run build
'
test -s "$stage/web/dist/index.html"
chown -hR root:root "$stage"
printf '%s\n' "$revision" >"$stage/.deployed-revision"

if [[ "${1:-}" == --check ]]; then
  echo "Build and tests passed for $revision. Candidate: $stage"
  exit 0
fi

idle() {
  python3 - "$data/studio.sqlite3" <<'PY'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

database = Path(sys.argv[1]).as_uri() + '?mode=ro'
with closing(sqlite3.connect(database, uri=True, timeout=10)) as db:
    tables = {
        'messages': ('running', 'streaming', 'sending', 'starting', 'retrying', 'queued', 'pending'),
        # Queued conversion work is durable and can be claimed after restart.
        'converter_jobs': ('running',),
        'storage_jobs': ('queued', 'running'),
    }
    for table, states in tables.items():
        query = f"SELECT COUNT(*) FROM {table} WHERE status IN ({','.join('?' for _ in states)})"
        if db.execute(query, states).fetchone()[0]:
            raise SystemExit(f'Active work in {table}. Let it finish, then rerun packaging-release.')
PY
}

health() {
  for _ in {1..25}; do
    if curl -fsS --max-time 2 http://127.0.0.1:8876/api/health >/dev/null 2>&1; then
      for path in / /images/ /admin/; do
        local page
        page=$(curl -fsS --max-time 3 "http://127.0.0.1:8876$path") || return 1
        [[ "${page,,}" == *'<!doctype html>'* ]] || return 1
      done
      return 0
    fi
    sleep 1
  done
  return 1
}

old_link=''
original="$releases/previous-$stamp"
backup="$state/$stamp.sqlite3"
if [[ -L "$live" ]]; then
  old_link=$(readlink -f "$live")
  [[ "$old_link" == "$releases/"* && -d "$old_link" ]]
else
  [[ -d "$live" && ! -e "$original" ]]
fi

idle
trap 'systemctl start "$service" || true' EXIT
systemctl stop "$service"
idle
umask 077
python3 - "$data/studio.sqlite3" "$backup" <<'PY'
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

source, destination = map(Path, sys.argv[1:])
if destination.exists():
    raise SystemExit('Database backup path already exists')
with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as db:
    with closing(sqlite3.connect(destination)) as snapshot:
        db.backup(snapshot)
        if snapshot.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise SystemExit('Database snapshot failed integrity check')
os.chmod(destination, 0o600)
PY

ln -s "$stage" "$stage.activate"
restore_previous() {
  systemctl stop "$service" || true
  if [[ -L "$live" && "$(readlink -f "$live")" == "$stage" ]]; then
    unlink "$live"
  fi
  if [[ -n "$old_link" && ! -e "$live" ]]; then
    ln -s "$old_link" "$live"
  elif [[ -d "$original" && ! -e "$live" ]]; then
    mv -T "$original" "$live"
  fi
  systemctl start "$service"
}
trap restore_previous EXIT
if [[ -z "$old_link" ]]; then mv -T "$live" "$original"; fi
mv -Tf "$stage.activate" "$live"
systemctl start "$service"
health
printf '%s\n' "$revision" >"$state/deployed"
trap - EXIT
echo "Deployed $revision. Database backup: $backup"
