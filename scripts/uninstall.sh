#!/usr/bin/env bash
set -euo pipefail

echo "[GarduX] Stopping and removing systemd service..."
sudo systemctl stop gardux.service || true
sudo systemctl disable gardux.service || true
sudo rm -f /etc/systemd/system/gardux.service
sudo systemctl daemon-reload
echo "[GarduX] Uninstalled service. Project files and data/ were preserved."
