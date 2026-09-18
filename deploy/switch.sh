#!/bin/bash
set -euo pipefail
curl --fail --silent http://127.0.0.1:8876/api/health
backup=/root/ai-packaging-backups/20260916
install -d -m 0700 "$backup"
cp -n /etc/nginx/sites-available/packform "$backup/packform.before-switch" || true
install -m 0644 /opt/ai-packaging-studio/deploy/packform.nginx.conf /etc/nginx/sites-available/packform
if ! nginx -t; then
    cp "$backup/packform.before-switch" /etc/nginx/sites-available/packform
    exit 1
fi
systemctl reload nginx
curl --fail --silent https://154.39.79.69/api/health
printf '\nHTTPS_SWITCH_OK\n'
