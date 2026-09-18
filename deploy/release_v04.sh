#!/bin/bash
set -euo pipefail
cd /opt/ai-packaging-studio-staging
sha256sum --check /opt/ai-packaging-studio-staging/.v04-verified.sha256
# Refuse to interrupt any active user conversation.
/opt/ai-packaging-studio/.venv/bin/python - <<'PY'
import hashlib,secrets,sqlite3,time,httpx
db=sqlite3.connect('/var/lib/ai-packaging-studio/studio.sqlite3')
token=secrets.token_urlsafe(48);digest=hashlib.sha256(token.encode()).hexdigest()
user=db.execute('SELECT id FROM users LIMIT 1').fetchone()[0]
db.execute('INSERT INTO sessions VALUES (?,?,?)',(digest,user,time.time()+60));db.commit()
try:
    result=httpx.get('http://127.0.0.1:8876/api/status',headers={'Cookie':'ai_packaging_session='+token},timeout=30)
    result.raise_for_status();assert result.json()['active_count']==0,'User turn still active'
finally:
    db.execute('DELETE FROM sessions WHERE token=?',(digest,));db.commit();db.close()
PY
backup=/root/ai-packaging-backups/20260918-v04
install -d -m 0700 "$backup"
if [ ! -f "$backup/source-before-v04.tar.gz" ]; then
    tar --exclude=.venv --exclude=node_modules --exclude=deploy.tar.gz --exclude=__pycache__ -czf "$backup/source-before-v04.tar.gz" -C /opt/ai-packaging-studio .
fi
BACKUP_FILE="$backup/studio-before-v04.sqlite3" /opt/ai-packaging-studio/.venv/bin/python - <<'PY'
import os,sqlite3
from pathlib import Path
file=Path(os.environ['BACKUP_FILE'])
if not file.exists():
    source=sqlite3.connect('/var/lib/ai-packaging-studio/studio.sqlite3')
    target=sqlite3.connect(file);source.backup(target);target.close();source.close()
PY
tar -xzf /opt/ai-packaging-studio/deploy.tar.gz -C /opt/ai-packaging-studio
chown -R root:packaging-studio /opt/ai-packaging-studio/app /opt/ai-packaging-studio/skills /opt/ai-packaging-studio/web/dist /opt/ai-packaging-studio/deploy /opt/ai-packaging-studio/downloads
chmod -R g+rX /opt/ai-packaging-studio/app /opt/ai-packaging-studio/skills /opt/ai-packaging-studio/web/dist /opt/ai-packaging-studio/deploy /opt/ai-packaging-studio/downloads
if [ ! -f "$backup/ai-packaging.service" ]; then
    cp /etc/systemd/system/ai-packaging.service "$backup/ai-packaging.service"
fi
install -d -m 0700 -o packaging -g packaging-studio /home/packaging/.codex/account-vault
install -m 0644 /opt/ai-packaging-studio/deploy/ai-packaging.service /etc/systemd/system/ai-packaging.service
systemctl daemon-reload
systemctl restart ai-packaging
for attempt in $(seq 1 20); do
    if curl --fail --silent http://127.0.0.1:8876/api/health; then break; fi
    sleep 1
done
curl --fail --silent https://154.39.79.69/api/health
systemctl is-active ai-packaging
