#!/usr/bin/env bash
# Send the manual labels made on this machine to the deployed app. Only labels travel:
# the production database is backed up first, previewed, and changed only after you agree.
# A newer decision made on the live site is kept. Deploy before the first use.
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

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
.venv/bin/python -m scripts.backup_labels export --to "$tmp"
file="$(ls "$tmp")"

vm() { gcloud compute ssh "$VM_NAME" --zone="$ZONE" --project="$PROJECT_ID" --command="$1"; }
gcloud compute scp "$tmp/$file" "$VM_NAME:/tmp/$file" --zone="$ZONE" --project="$PROJECT_ID"
restore="cd $APP_DIR && ./.venv/bin/python -m scripts.backup_labels restore /tmp/$file"

echo "==> Preview (nothing is written yet)"
vm "$restore --dry-run"
read -r -p "Apply these to production? [y/N] " answer
if [ "$answer" = "y" ]; then
  vm "cd $APP_DIR && python3 scripts/vm_backup_databases.py data \$HOME/db_backups && $restore"
fi
vm "rm -f /tmp/$file"
