# GarduX

**Universal Real-Time Server Monitoring, Power Cost & Cloudflare Service Cockpit**

[![License: MIT](https://img.shields.io/badge/License-MIT-sky.svg)](LICENSE)

GarduX is a lightweight, self-hosted **Dark NOC Cockpit** for **Proxmox VE (Full Mode)** and **Generic Linux / Docker (Universal Mode)**. It unifies hardware thermals, SMART disk health, real-time Watt/kWh electricity cost tracking, Proxmox VM/LXC control, and **Cloudflare Tunnel auto-discovery with per-web resource mapping** behind a smartphone-style **3×3 Pattern Lock**.

---

## Key Features / Fitur Utama

- **Pattern Lock Authentication (Zero-Account):** 3×3 SVG Pattern Lock (Touch + Mouse + Stealth Mode), `Argon2id` hash, adaptive `HttpOnly`/`SameSite=Strict` signed session cookie, and `CF-Connecting-IP` rate limiting (5 failures = 15m block + Telegram alert).
- **Real-Time WebSocket Cockpit (2s):** Live Apache ECharts gauges (CPU, RAM, IO Delay, CPU Temp), dual-axis Thermal vs Power chart, storage pools, and network RX/TX.
- **Power & Billing Engine:** Supports **Smart Plug (Tasmota HTTP / MQTT)**, **Intel RAPL**, or **CPU Estimator**. Persists 1-minute kWh & cost into SQLite (default IDR / PLN Rp 1,444.70/kWh) with 30-day projection and CSV export.
- **Cloudflare Tunnel Auto-Discovery & Resource Mapper:** Automatically reads `ingress` rules from Cloudflare API or `/etc/cloudflared/config.yml`, runs HTTP health checks, and maps targets to Proxmox LXC/VM, Docker containers, or OS PIDs.
- **Proxmox VE Control:** Manage QEMU VMs and LXC containers (`Start`, `Shutdown`, `Reboot`) directly from the cockpit.
- **Telegram Alert Engine:** Cooldown-protected alerts (15m/category) for CPU temperature, disk usage, SMART failure, web service down, and brute-force attempts.

---

## Quick Start / Instalasi Cepat

### Option 1: Docker Compose (Universal)
```bash
git clone https://github.com/your-org/gardux.git
cd gardux
cp .env.example .env
docker compose up -d --build
```
Open `http://<server-ip>:8440` in your browser to complete the **First-Run Setup Wizard**.

### Option 2: Ubuntu / Debian / Proxmox Host (`systemd`)
```bash
git clone https://github.com/your-org/gardux.git
cd gardux
chmod +x scripts/install.sh
./scripts/install.sh
```

### Option 3: Demo Mode (Preview without Sensors/Proxmox)
```bash
GARDUX_DEMO_MODE=true uvicorn app.main:app --host 0.0.0.0 --port 8440
```

---

## Integrations / Panduan Integrasi

### 1. Proxmox VE API Token
1. In Proxmox Web UI: **Datacenter → Permissions → API Tokens → Add**.
2. Select user (e.g. `root@pam`), Token ID `gardux`, and uncheck *Privilege Separation* (or grant `VM.Audit`, `VM.PowerMgmt`, `Sys.Audit`).
3. Enter URL (`https://IP:8006`), Node Name, Token ID (`root@pam!gardux`), and Secret in GarduX Setup Wizard.

### 2. Cloudflare Tunnel (`cloudflared`)
- Point your Cloudflare Tunnel public hostname to `http://localhost:8440` (or the LXC/container IP).
- GarduX sends WebSocket keep-alive pings every **25 seconds** to prevent Cloudflare's 100s idle timeout.
- Provide a Cloudflare API Token with **Account: Cloudflare Tunnel: Read** permission (or mount `/etc/cloudflared/config.yml`) for automatic web discovery.

### 3. CLI Recovery (Forgot Pattern / Lupa Pola)
```bash
cd backend
python -m gardux.cli reset-pattern
```
