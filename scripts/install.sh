#!/usr/bin/env bash
set -euo pipefail

INSTALL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "[GarduX] Installing from ${INSTALL_DIR}..."

if command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update -qq
  sudo apt-get install -y -qq python3 python3-venv python3-pip lm-sensors smartmontools
fi

cd "${INSTALL_DIR}"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r backend/requirements.txt -q

if [ ! -f .env ]; then
  cp .env.example .env
  SECRET=$(cd backend && ../.venv/bin/python -m gardux.cli create-secret)
  sed -i "s|^APP_SECRET=.*|APP_SECRET=${SECRET}|" .env
  echo "[GarduX] Generated .env with secure APP_SECRET"
fi

mkdir -p data

SERVICE_FILE="/etc/systemd/system/gardux.service"
sudo tee "${SERVICE_FILE}" >/dev/null <<EOF
[Unit]
Description=GarduX Dark NOC Cockpit
After=network.target

[Service]
Type=simple
WorkingDirectory=${INSTALL_DIR}/backend
EnvironmentFile=${INSTALL_DIR}/.env
ExecStart=${INSTALL_DIR}/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8440
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now gardux.service
echo "[GarduX] Installed and running at http://$(hostname -I | awk '{print $1}'):8440"
