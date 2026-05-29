#!/usr/bin/env bash
# =============================================================================
# fx-agent systemd installer.
# Idempotent: re-running is safe.
#
# Usage: sudo bash deploy/install-services.sh
# =============================================================================
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
UNITS=(fx-api.service fx-agent-loop.service fx-stream.service fx-prefect.service)

if [[ $EUID -ne 0 ]]; then
  echo "must run as root (sudo)" >&2
  exit 1
fi

mkdir -p "$REPO_DIR/logs"
chown -R hassan:hassan "$REPO_DIR/logs"

for u in "${UNITS[@]}"; do
  src="$REPO_DIR/deploy/systemd/$u"
  dst="/etc/systemd/system/$u"
  if [[ ! -f "$src" ]]; then
    echo "missing $src" >&2
    exit 2
  fi
  ln -sf "$src" "$dst"
  echo "installed: $dst -> $src"
done

systemctl daemon-reload

echo
echo "Enable & start each as you wish:"
for u in "${UNITS[@]}"; do
  echo "  systemctl enable --now $u"
done
