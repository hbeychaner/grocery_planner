#!/usr/bin/env bash
# Combine the local and production databases: each side gets the rows only the other has.
# Rows are only inserted, never changed or removed. Both sides are backed up, and production
# is written only after you agree. Accounts and chats (users.db) stay where they are.
set -euo pipefail
cd "$(dirname "$0")/.."

_read_env_var() {
  grep -E "^$1=" .env 2>/dev/null | tail -n 1 | cut -d '=' -f2- | tr -d '"' | tr -d "'" | tr -d '\r' || true
}

PROJECT_ID="${PROJECT_ID:-${GCP_PROJECT_ID:-$(_read_env_var GCP_PROJECT_ID)}}"
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
ZONE="${ZONE:-us-central1-a}"
VM_NAME="${VM_NAME:-grocery-planner-vm}"
APP_DIR="/opt/grocery_planner"
DATABASES="price_history.db translations.db"

vm() { gcloud compute ssh "$VM_NAME" --zone="$ZONE" --project="$PROJECT_ID" --command="$1" </dev/null; }
copy() { gcloud compute scp "$@" --zone="$ZONE" --project="$PROJECT_ID"; }

tmp="$(mktemp -d)"
remote="$(vm 'mktemp -d /tmp/grocery_sync.XXXXXX' | tr -d '\r' | tail -n 1)"
case "$remote" in /tmp/grocery_sync.*) ;; *) echo "ERROR: could not create a folder on the server"; exit 1 ;; esac
trap 'rm -rf "$tmp"; vm "rm -rf $remote" || true' EXIT

echo "==> Backing up this machine and copying its databases to the server"
.venv/bin/python scripts/vm_backup_databases.py data data/backups/before-sync
local_copy="$(ls -d data/backups/before-sync/* | tail -n 1)"
(cd "$local_copy" && tar -czf "$tmp/local.tar.gz" $DATABASES)
copy "$tmp/local.tar.gz" scripts/merge_databases.py scripts/vm_backup_databases.py "$VM_NAME:$remote/"
vm "cd $remote && mkdir local && tar -xzf local.tar.gz -C local"

echo "==> Production would receive (nothing is written yet)"
vm "python3 $remote/merge_databases.py $remote/local $APP_DIR/data"
read -r -p "Add these rows to production? [y/N] " answer
if [ "$answer" = "y" ]; then
  vm "python3 $remote/vm_backup_databases.py $APP_DIR/data \$HOME/db_backups && python3 $remote/merge_databases.py $remote/local $APP_DIR/data --apply"
fi

echo "==> Bringing production's rows to this machine"
vm "python3 $remote/vm_backup_databases.py $APP_DIR/data $remote/production && cd $remote/production/* && tar -czf $remote/production.tar.gz $DATABASES"
copy "$VM_NAME:$remote/production.tar.gz" "$tmp/"
mkdir "$tmp/production" && tar -xzf "$tmp/production.tar.gz" -C "$tmp/production"
.venv/bin/python scripts/merge_databases.py "$tmp/production" data --apply
