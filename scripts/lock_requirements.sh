#!/usr/bin/env bash
# Pin the exact Python packages, for the server, Docker and development alike (Python 3.11+).
# Versions already pinned are kept. To update them: --upgrade, or --upgrade-package NAME.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v uv >/dev/null || { echo "ERROR: uv is missing. Run: brew install uv" >&2; exit 1; }

compile() {
  uv pip compile -q --universal --python-version 3.11 --no-annotate \
    --custom-compile-command scripts/lock_requirements.sh "$@"
}
compile requirements-deploy.in -o requirements-deploy.txt "$@"
# The constraint keeps development on the same versions as the server
compile requirements.in -c requirements-deploy.txt -o requirements.txt "$@"
