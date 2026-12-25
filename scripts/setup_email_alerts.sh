#!/usr/bin/env bash
# One-time setup of failure emails from the server. Deploy first. Safe to run again.
#
# Needs a Gmail app password (https://myaccount.google.com/apppasswords), which requires
# 2-Step Verification. It can be revoked there at any time. Emails go from that account to itself.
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

vm() { gcloud compute ssh "$VM_NAME" --zone="$ZONE" --project="$PROJECT_ID" --command="$1"; }

read -r -p "Gmail address: " address
read -r -s -p "App password (16 letters, not shown): " password
echo
password="${password//[[:space:]]/}"
if ! [[ "$address" =~ ^[^[:space:]@]+@[^[:space:]@]+$ && "$password" =~ ^[a-z]{16}$ ]]; then
  echo "ERROR: Enter a full email address and the 16-letter app password, not your normal password." >&2
  exit 1
fi

echo "==> Saving the settings on $VM_NAME and sending a test email..."
# Sent through the encrypted connection, never as an argument or a file in /tmp
printf 'ALERT_EMAIL=%s\nALERT_EMAIL_PASSWORD=%s\n' "$address" "$password" | vm "set -e; umask 077; cd $APP_DIR
  new=\$(cat)
  sed -i '/^ALERT_EMAIL=/d; /^ALERT_EMAIL_PASSWORD=/d' .env
  printf '%s\n' \"\$new\" >> .env
  ./.venv/bin/python -m scripts.send_test_alert
  sudo systemctl restart grocery-planner"
echo "✅ Check your inbox for \"Grocery Planner: test alert\"."
