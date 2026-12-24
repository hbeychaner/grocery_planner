#!/usr/bin/env bash
# One-time setup of the nightly backup from the server to Google Drive. Deploy first.
#
# Needs a Google OAuth client of type "Desktop app" (steps in PRODUCT_TYPING_PLAN.md). With its
# own client and the drive.file scope, the server can only reach files this backup created,
# not the rest of your Drive or other projects' backups. Safe to run again.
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
REMOTE="grocery-gdrive"
DESTINATION="$REMOTE:GroceryPlannerBackups"

vm() { gcloud compute ssh "$VM_NAME" --zone="$ZONE" --project="$PROJECT_ID" --command="$1"; }

command -v rclone >/dev/null || { echo "ERROR: rclone is missing. Run: brew install rclone" >&2; exit 1; }

if ! rclone listremotes | grep -qx "$REMOTE:"; then
  echo "==> Turning on the Google Drive API in $PROJECT_ID..."
  gcloud services enable drive.googleapis.com --project="$PROJECT_ID"
  read -r -p "OAuth client ID: " client_id
  read -r -s -p "OAuth client secret (not shown): " client_secret
  echo
  if [ -z "$client_id" ] || [ -z "$client_secret" ]; then
    echo "ERROR: Both are needed; without them rclone falls back to its shared client." >&2
    exit 1
  fi
  echo "==> Your browser opens now. Choose the Google account whose Drive should hold the backups."
  rclone config create "$REMOTE" drive client_id="$client_id" client_secret="$client_secret" scope=drive.file >/dev/null
fi
if ! rclone mkdir "$DESTINATION"; then
  echo "ERROR: Google Drive refused. To start over: rclone config delete $REMOTE" >&2
  exit 1
fi

echo "==> Installing rclone and this one Drive connection on $VM_NAME..."
vm "command -v rclone >/dev/null || (sudo apt-get update -qq && sudo apt-get install -y -qq rclone)"
# Sent through the encrypted connection, never as an argument or a file in /tmp
rclone config show "$REMOTE" | vm "umask 077 && mkdir -p ~/.config/rclone && cat > ~/.config/rclone/rclone.conf"
vm "set -e; cd $APP_DIR
  sed -i '/^BACKUP_DESTINATION=/d' .env
  echo 'BACKUP_DESTINATION=$DESTINATION' >> .env
  echo '==> First backup...'
  ./.venv/bin/python -m scripts.backup_labels export --databases --to '$DESTINATION'
  sudo systemctl restart grocery-planner"

echo "==> In Google Drive now:"
rclone lsl "$DESTINATION"
echo "✅ The server now backs up to Google Drive every night. The Review tab shows the last one."
