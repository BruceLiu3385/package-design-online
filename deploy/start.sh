#!/bin/bash
set -euo pipefail
test -f /opt/ai-packaging-studio/web/dist/index.html
test -f /home/packaging/.codex/accounts/current/auth.json
install -d -m 0750 -o packaging -g packaging-studio /var/lib/ai-packaging-studio
STUDIO_DATA=/var/lib/ai-packaging-studio /opt/ai-packaging-studio/.venv/bin/python - <<'PY'
import os, sqlite3, sys
sys.path.insert(0,'/opt/ai-packaging-studio')
from app import store as s
s.init()
source=sqlite3.connect('file:/var/lib/packaging-studio/studio.sqlite3?mode=ro',uri=True)
users=source.execute('SELECT id,username,password_hash FROM users').fetchall()
with s.connect() as dest:
    dest.executemany('INSERT OR IGNORE INTO users VALUES (?,?,?)',users)
print('Existing website accounts migrated:',len(users))
source.close()
PY
chown -R packaging:packaging-studio /var/lib/ai-packaging-studio
install -m 0644 /opt/ai-packaging-studio/deploy/ai-packaging.service /etc/systemd/system/ai-packaging.service
systemctl daemon-reload
systemctl enable --now ai-packaging
sleep 3
systemctl is-active ai-packaging
curl --fail --silent http://127.0.0.1:8876/api/health
