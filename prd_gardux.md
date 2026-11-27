# Product Requirements Document (PRD) & Technical Blueprint: GarduX

**Nama Proyek:** GarduX  
**Tagline:** *Universal Real-Time Server Monitoring, Power Cost & Cloudflare Service Cockpit*  
**Target Platform:** Proxmox VE (Full Mode) & Generic Linux / Docker (Universal Mode)  
**Lisensi & Distribusi:** Open-Source (MIT License) — GitHub Ready  
**Aksesibilitas:** Local LAN & Online via Cloudflare Tunnel (`cloudflared`)  
**Bahasa Antarmuka:** Multi-Bahasa (Bahasa Indonesia & English)

---

## 1. Ringkasan Eksekutif & Tujuan Produk

**GarduX** adalah panel monitoring dan kontrol server *self-hosted* berbasis web yang ringan, *real-time*, dan dirancang dengan antarmuka **Dark NOC Cockpit**. Panel ini menyatukan seluruh instrumen vital server dalam satu layar: kesehatan & suhu hardware, kalkulator konsumsi listrik (Watt, kWh, dan biaya multi-mata uang dengan default Rupiah/PLN), manajemen VM/LXC Proxmox, serta **auto-discovery aplikasi web yang terhubung melalui Cloudflare Tunnel beserta pelacakan konsumsi resource per web**.

Untuk menjaga kecepatan akses sekaligus keamanan saat dipublikasikan online melalui `cloudflared`, GarduX menggunakan **Pattern Lock Authentication** (kunci pola seperti smartphone) yang divalidasi sepenuhnya di sisi backend tanpa sistem username/password.

### Prinsip Arsitektur Utama
1. **Zero-Config & Universal:** Pengguna GitHub cukup menjalankan 1 perintah instalasi atau Docker Compose, lalu melakukan konfigurasi lewat *Setup Wizard* di browser tanpa mengedit kode sumber.
2. **Graceful Degradation (Auto-Detect):** Jika modul tertentu tidak tersedia (misalnya berjalan di VPS tanpa sensor suhu, tanpa Proxmox, atau tanpa Docker), UI otomatis menyesuaikan status modul menjadi *Standby/Disabled* tanpa *crash*.
3. **Ringan & Real-Time:** Total konsumsi RAM backend + agent ditargetkan **di bawah 100 MB** dengan pembaruan metrik via WebSocket setiap **2 detik**.
4. **Cloudflare-Native Security:** Mendukung header `CF-Connecting-IP` untuk *rate-limiting* akurat dan WebSocket *heartbeat* agar koneksi tidak diputus oleh timeout Cloudflare.

---

## 2. Arsitektur Sistem & Tech Stack

### 2.1 Tech Stack
* **Backend Core:** Python 3.11+, FastAPI, Uvicorn, Pydantic v2, Asyncio background tasks.
* **Database & Penyimpanan:** SQLite3 (WAL mode) + SQLAlchemy Async (`aiosqlite`).
* **Keamanan & Kriptografi:** `argon2-cffi` (hash Pattern Lock), `cryptography.fernet` (enkripsi API token Proxmox/Cloudflare/Telegram di database), `itsdangerous` (signed session cookie).
* **Host Telemetry Agent:** Python ringan (`psutil`, subprocess `sensors -j`, `smartctl -a -j`, `/proc/net/dev`, `intel-rapl`, `docker` SDK). Dapat berjalan menyatu di proses backend (jika install langsung di host) atau terpisah sebagai HTTP microservice lokal di port `9105` (jika panel berjalan di dalam LXC/Docker).
* **Frontend:** HTML5 + Tailwind CSS (bundled static CSS agar 100% jalan offline/LAN) + Alpine.js + **Apache ECharts** (gauge, sparkline, multi-series area chart) + Lucide Icons.
* **Internasionalisasi (i18n):** JSON dictionary (`id.json`, `en.json`) dengan toggle bahasa instan di header.

### 2.2 Diagram Alur Data
```text
[Browser / HP / Tablet] <--- HTTPS + WSS (Cloudflare Tunnel / LAN) ---> [GarduX Backend (FastAPI :8440)]
                                                                                |
       +--------------------------------+---------------------------------------+--------------------------------+
       |                                |                                       |                                |
       v                                v                                       v                                v
[Host Telemetry Agent]         [Proxmox VE API]                      [Cloudflare Tunnel API /          [Power Source]
- lm-sensors (suhu/fan)        - Node status & IO Delay               local config.yml]                - Smart Plug (Tasmota/MQTT)
- smartctl (SMART SSD/HDD)     - Storage pools                       - Auto-discover hostnames         - intel-rapl (CPU power)
- /proc/net/dev & ping         - VM (QEMU) & LXC list/control        - Target IP:Port mapping          - Software CPU Estimator
- Docker socket / ss PID       - IP-to-Guest mapping                 - HTTP Health Check & Latency
```

---

## 3. Spesifikasi Fitur & Instrumen Lengkap

### 3.1 Autentikasi Pattern Lock (Tanpa Akun)
* **Grid Pola:** Grid 3x3 (9 titik bernomor `1`–`9`), minimal **5 titik terhubung** untuk validasi.
* **Interaksi Universal:** Menggunakan HTML5 SVG + *Pointer Events* (`pointerdown`, `pointermove`, `pointerup`) sehingga halus digunakan dengan jari (HP/tablet) maupun mouse (desktop).
* **Mode Stealth:** Tombol toggle *"Sembunyikan Garis / Hide Pattern Path"* di layar kunci agar aman dibuka di tempat umum.
* **Validasi Backend:** Frontend hanya mengirim array urutan titik (contoh: `{"pattern": [1, 4, 7, 8, 9]}`) ke `POST /api/auth/verify`. Backend memverifikasi terhadap hash `Argon2id` di SQLite.
* **Proteksi Sesi:**
  * Menerbitkan *signed session cookie* (`gardux_session`) dengan flag `HttpOnly=True`, `SameSite=Strict`, dan `Secure` adaptif (aktif otomatis saat request berasal dari HTTPS / `X-Forwarded-Proto: https`).
  * Middleware wajib memproteksi seluruh route `/api/*` (kecuali `/api/auth/*` dan `/api/setup/*`) serta handshake WebSocket `/ws/metrics`.
  * Pengaturan durasi sesi (1 jam, 24 jam, 7 hari) + tombol **Lock Now** di pojok kanan atas.
* **Anti-Brute Force & Cloudflare Proxy:**
  * Membaca IP asli klien dari header `CF-Connecting-IP` (jika opsi *Behind Cloudflare* aktif) agar tidak mengira semua user berasal dari `127.0.0.1`.
  * Maksimal **5 kali gagal** berturut-turut per IP -> IP diblokir otomatis selama **15 menit** + kirim notifikasi peringatan ke Telegram.
* **CLI Recovery (Lupa Pola):** Perintah terminal `python -m gardux.cli reset-pattern` menghapus hash pola di database sehingga panel kembali meminta pembuatan pola baru saat dibuka.

### 3.2 First-Run Setup Wizard (Universal Onboarding)
Saat `settings.is_setup_completed == False`, semua akses diarahkan ke `/setup`:
1. **Step 1 — Bahasa & Keamanan:** Pilih bahasa (`ID`/`EN`), buat Pattern Lock (gambar 2x untuk konfirmasi).
2. **Step 2 — Mode Server:** Pilih **Proxmox VE** (input URL `https://IP:8006`, Node Name, API Token ID & Secret, opsi skip SSL verify) atau **Generic Linux / Docker**.
3. **Step 3 — Listrik & Tarif:** Pilih mata uang (`IDR`, `USD`, `EUR`, custom symbol), input tarif per kWh (default Indonesia: `1444.70`), pilih sumber daya:
   * *Mode 1 (Smart Plug):* URL Tasmota HTTP (`/cm?cmnd=Status%208`) atau broker MQTT (host, topic, JSON key Watt).
   * *Mode 2 (Hardware RAPL):* Membaca `/sys/class/powercap/intel-rapl` + input *Base System Overhead Watt* (misal PSU + kipas + disk = 18W).
   * *Mode 3 (Estimasi Software):* Input *Idle Watt* (misal 25W) & *Full Load Watt* (misal 95W).
4. **Step 4 — Integrasi Opsional:** Cloudflare API Token + Account ID + Tunnel ID (atau path `/etc/cloudflared/config.yml`), serta Telegram Bot Token + Chat ID.
*Seluruh secret/token wajib dienkripsi dengan Fernet sebelum disimpan ke SQLite.*

### 3.3 Instrumen Monitoring Real-Time (WebSocket Tiap 2 Detik)
1. **Header Status Strip (Sticky Top):**
   * Nama Server / Node, indikator Live Pulse (Hijau/Merah), Uptime, Suhu CPU Peak (°C), Daya Real-Time (Watt), Biaya Bulan Ini (Rp), Ping Internet (`1.1.1.1` dalam ms), Toggle Bahasa, dan Tombol Kunci Pola.
2. **Tab 1: Overview (Cockpit)**
   * 4 Gauge Interaktif (Apache ECharts): **CPU Usage (%)**, **RAM Usage (%)**, **IO Delay (%)**, dan **Suhu CPU (°C)**.
   * Grafik Garis Ganda Real-Time (24 jam terakhir): **Suhu CPU (°C) vs Konsumsi Daya (Watt)**.
   * Ringkasan Storage Pool (progress bar persentase + kapasitas terpakai/total) & Live Network Traffic RX/TX (Mbps).
   * Widget ringkas status **Active Web Services** (berapa Online / Down) & jumlah **VM/LXC** (Running / Stopped).
3. **Tab 2: Active Web Services (Cloudflare Auto-Discovery & Resource Mapper)**
   * **Sinkronisasi Otomatis (tiap 30 detik):** Mengambil daftar `ingress` dari Cloudflare API (`GET /accounts/{account_id}/cfd_tunnel/{tunnel_id}/configurations`) atau membaca file lokal `config.yml`. Domain baru otomatis muncul tanpa input manual.
   * **Health Check Otomatis:** Melakukan request HTTP HEAD/GET (timeout 5 detik) ke tiap domain/target lokal untuk mencatat kode status (`200`, `301`, `502`, `504`, `ERR`) dan *latency* (ms).
   * **Resource Mapper Engine:** Mencocokkan target `service` (contoh `http://192.168.123.12:8080` atau `http://localhost:3000`) secara berjenjang:
     1. *Match Proxmox Guest:* Cocokkan IP dengan daftar IP LXC/VM -> tampilkan CPU%, RAM (MB/Limit), Disk, dan tipe (`LXC 102` / `VM 105`).
     2. *Match Docker Container:* Jika IP lokal/host, cocokkan Port dengan container mapping via Docker Socket -> tampilkan CPU% & RAM live dari `docker stats`.
     3. *Match OS Process:* Jika non-Docker, lacak PID pemilik port via `ss`/`psutil` -> jumlahkan CPU% dan RSS RAM proses induk & anaknya.
     4. *Fallback:* Jika tidak dapat dipetakan (misal shared PHP-FPM di 1 port 80), tampilkan status *"Shared Host Process"* + tetap tampilkan status HTTP & latency.
   * **Kartu Web UI:** Menampilkan nama domain (clickable), badge `This Panel` jika domain tersebut adalah GarduX sendiri, status pulse, HTTP code + ms, lokasi (`LXC 102 • :80`), bar CPU & RAM + mini sparkline, serta tombol **Restart Target** (untuk LXC/Docker yang terpetakan).
4. **Tab 3: Listrik & Billing (Energy & Cost)**
   * Kartu besar: **Daya Saat Ini (Watt)**, **Hari Ini (kWh & Rp)**, **Bulan Berjalan (kWh & Rp)**, dan **Proyeksi 30 Hari (Rp)**.
   * **Rumus Pencatatan Persisten (Tiap 1 Menit ke SQLite):**
     - `kWh_1m = (Avg_Watt_1m * (1 / 60)) / 1000`
     - `Cost_1m = kWh_1m * Tariff_Per_kWh`
   * Grafik batang konsumsi harian selama 30 hari terakhir + tabel riwayat bulanan (dapat diekspor ke CSV).
   * Form kalibrasi cepat: ubah tarif/kWh, mata uang, dan sumber daya listrik.
5. **Tab 4: Hardware, Thermal & Disk SMART**
   * Kartu suhu detail: CPU Package, per-Core CPU, Motherboard/Chipset, dan kecepatan Kipas (RPM).
   * Tabel Kesehatan Disk (`smartctl -a -j`): Nama perangkat (`/dev/sda`, `/dev/nvme0n1`), Model, Suhu Disk (°C), Status SMART (`PASSED`/`FAILED`), **SSD Wearout / Percentage Used (%)**, Power-On Hours, dan Reallocated/Bad Sectors.
6. **Tab 5: VM & LXC Control (Khusus Mode Proxmox)**
   * Tabel/Grid seluruh VM (QEMU) dan LXC: VMID, Nama, Status, IP Address, CPU%, RAM, Disk, Uptime.
   * Tombol aksi cepat dengan dialog konfirmasi: **Start**, **Graceful Shutdown**, **Reboot**.
7. **Tab 6: Sistem, Keamanan, Alert & Pengaturan**
   * Status Service Kritis (`pveproxy`, `pvedaemon`, `sshd`, `cloudflared`, `docker`, `nut-client`).
   * Status UPS (opsional via `upsc` jika tersedia: baterai %, beban %, status `OL`/`OB`).
   * Log Percobaan Login SSH Gagal & Log Percobaan Salah Pola GarduX.
   * Konfigurasi **Telegram Alert Engine** beserta tombol *Test Alert* dan ambang batas (Threshold):
     * Suhu CPU > X °C (default 75°C)
     * Disk Usage > X % (default 85%)
     * Disk SMART Failed
     * Web Service di Cloudflare Tunnel berubah dari UP ke DOWN
     * Salah Pattern Lock 5x (Brute-force alert)

---

## 4. Skema Database (SQLite3 - WAL Mode)

```sql
-- 1. Pengaturan Global & Kredensial Terenkripsi
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,           -- Plain JSON atau Fernet encrypted string
    is_encrypted BOOLEAN DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Autentikasi Pattern Lock & Rate Limit
CREATE TABLE auth_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    pattern_hash TEXT NOT NULL,    -- Argon2id hash
    session_ttl_hours INTEGER DEFAULT 24,
    behind_cloudflare BOOLEAN DEFAULT 1,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE auth_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ip_address TEXT NOT NULL,
    success BOOLEAN NOT NULL,
    user_agent TEXT,
    attempted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. Pencatatan Metrik & Listrik Per Menit (Retensi 30 Hari untuk detail, agregasi harian permanen)
CREATE TABLE metrics_minute (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    cpu_percent REAL,
    ram_percent REAL,
    io_delay REAL,
    cpu_temp_c REAL,
    power_watt REAL,
    energy_kwh REAL,               -- (power_watt / 60) / 1000
    cost_amount REAL,              -- energy_kwh * tariff
    rx_mbps REAL,
    tx_mbps REAL
);

CREATE TABLE energy_daily (
    date_str TEXT PRIMARY KEY,     -- Format YYYY-MM-DD
    avg_watt REAL,
    peak_watt REAL,
    total_kwh REAL,
    total_cost REAL,
    currency TEXT DEFAULT 'IDR'
);

-- 4. Cache & Riwayat Status Web Cloudflare Tunnel
CREATE TABLE web_services (
    hostname TEXT PRIMARY KEY,
    target_service TEXT NOT NULL,  -- misal http://192.168.123.12:80
    source_type TEXT,              -- 'proxmox_lxc', 'proxmox_vm', 'docker', 'process', 'unknown'
    source_id TEXT,                -- VMID / Container ID / PID
    last_status_code INTEGER,
    is_online BOOLEAN DEFAULT 0,
    latency_ms REAL,
    last_cpu_percent REAL,
    last_ram_mb REAL,
    last_ram_limit_mb REAL,
    last_checked_at TIMESTAMP
);

-- 5. Log Alert & Event Sistem
CREATE TABLE alert_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    severity TEXT NOT NULL,        -- 'info', 'warning', 'critical'
    category TEXT NOT NULL,        -- 'thermal', 'disk', 'web_down', 'security', 'power'
    message TEXT NOT NULL,
    notified_telegram BOOLEAN DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## 5. Kontrak API & WebSocket

### 5.1 REST Endpoints Utama
* `GET /api/setup/status` — Cek apakah setup wizard sudah selesai & mode demo aktif.
* `POST /api/setup/complete` — Simpan pola awal + konfigurasi awal (hanya aktif jika belum setup).
* `POST /api/auth/verify` — Verifikasi pola, cek rate limit IP, terbitkan cookie sesi.
* `POST /api/auth/logout` — Hapus sesi & kunci layar.
* `PUT /api/auth/change-pattern` — Ubah pola (wajib kirim pola lama + pola baru).
* `GET /api/history/metrics?range=24h` — Data historis grafik suhu, CPU, dan daya.
* `GET /api/energy/summary` — Ringkasan hari ini, bulan ini, proyeksi 30 hari, & tabel harian.
* `GET /api/energy/export.csv` — Ekspor laporan biaya listrik bulanan ke CSV.
* `GET /api/hardware/disks` — Detail SMART health seluruh disk.
* `GET /api/services/webs` — Daftar web Cloudflare Tunnel + resource mapper.
* `POST /api/services/webs/sync` — Paksa sinkronisasi ulang dari Cloudflare API sekarang.
* `POST /api/proxmox/guest/{type}/{vmid}/{action}` — Aksi `start`, `shutdown`, `reboot` untuk `qemu` atau `lxc`.
* `POST /api/docker/container/{container_id}/restart` — Restart container Docker terkait web.
* `GET /api/settings` & `PUT /api/settings` — Baca (secret di-mask) & update pengaturan.
* `POST /api/alerts/test-telegram` — Kirim pesan uji ke Telegram.

### 5.2 WebSocket Real-Time (`/ws/metrics`)
* **Interval Push:** Tiap **2 detik** mengirim payload JSON berisi: `host` (CPU, RAM, IO Delay, Load, Uptime, Network, Ping), `thermal` (CPU pkg, cores, fans), `power` (current watt, today kWh, month cost), `webs` (live CPU/RAM/status tiap domain), dan `guests_summary`.
* **Cloudflare Keep-Alive:** Server mengirim frame `{"type": "ping"}` setiap **25 detik** agar koneksi tidak diputus oleh timeout 100 detik Cloudflare Tunnel.

---

## 6. Struktur Repositori GitHub (Universal & Clean)

```text
gardux/
├── backend/
│   ├── app/
│   │   ├── main.py                # FastAPI entrypoint, static files, lifespan
│   │   ├── config.py              # Env loader, APP_SECRET, GARDUX_DEMO_MODE
│   │   ├── database.py            # SQLite async engine & init schema
│   │   ├── security.py            # Argon2 pattern, Fernet crypto, CF IP rate limiter
│   │   ├── cli.py                 # CLI tools (reset-pattern, create-secret)
│   │   ├── routers/               # auth.py, setup.py, metrics.py, proxmox.py, energy.py, settings.py
│   │   ├── collectors/
│   │   │   ├── host_hardware.py   # lm-sensors, hwmon, smartctl, /proc/net/dev, ping
│   │   │   ├── power_meter.py     # Smart Plug (Tasmota/MQTT), intel-rapl, CPU estimator
│   │   │   ├── proxmox_api.py     # Proxmox VE API Token client
│   │   │   ├── cloudflare_sync.py # Cloudflare Tunnel API & local config.yml parser
│   │   │   ├── resource_mapper.py # IP:Port -> Proxmox LXC/VM / Docker / OS PID
│   │   │   └── mock_generator.py  # Demo mode generator (untuk preview GitHub)
│   │   └── services/
│   │       ├── scheduler.py       # Loop 2s (WS), 30s (CF sync), 60s (kWh DB & Alert)
│   │       └── telegram_bot.py    # Async alert sender + cooldown anti-spam
│   └── requirements.txt
├── agent/                         # Standalone optional agent jika backend jalan di LXC terpisah
│   ├── host_agent.py              # Microservice ringan port 9105 + X-Agent-Key
│   └── requirements.txt
├── frontend/
│   ├── index.html                 # Main Cockpit SPA (Alpine.js + Tailwind + ECharts)
│   ├── setup.html                 # First-Run Setup Wizard
│   └── static/
│       ├── css/                   # Compiled Tailwind CSS + custom glassmorphism
│       ├── js/
│       │   ├── app.js             # WebSocket client, auto-reconnect, state management
│       │   ├── pattern-lock.js    # Interactive 3x3 SVG Pattern Lock (Touch + Mouse + Stealth)
│       │   ├── charts.js          # ECharts gauges, sparklines, dual-axis thermal/power chart
│       │   └── i18n.js            # ID & EN dictionary
├── scripts/
│   ├── install.sh                 # One-line installer Ubuntu/Debian/Proxmox (systemd)
│   └── uninstall.sh
├── docker-compose.yml             # Opsi universal Docker / CasaOS
├── Dockerfile
├── .env.example
├── .gitignore                     # Blokir .env, *.db, *.sqlite*, __pycache__, logs/
├── LICENSE                        # MIT License
└── README.md                      # Dokumentasi lengkap + panduan Cloudflare Tunnel
```

---

## 7. Tahapan Eksekusi Pembangunan (Panduan Bertahap)

Kerjakan proyek ini **secara berurutan per tahap**, dan verifikasi setiap tahap sebelum lanjut ke tahap berikutnya.

### Tahap 1: Fondasi Proyek, Database & Keamanan Pattern Lock
* **Tugas:**
  1. Buat struktur folder repositori sesuai Bagian 6, lengkap dengan `.gitignore`, `.env.example`, dan `requirements.txt`.
  2. Implementasikan `database.py` dengan SQLite WAL mode dan inisialisasi seluruh tabel dari Bagian 4.
  3. Implementasikan `security.py`: enkripsi Fernet (`APP_SECRET` auto-generated jika belum ada di `.env`), hashing pola `Argon2id`, *signed session cookie* adaptif HTTP/HTTPS, serta IP extraction yang mendukung `CF-Connecting-IP` dan *rate limiter* (5x gagal = blokir 15 menit).
  4. Buat `cli.py` dengan perintah `reset-pattern`.
* **Kriteria Selesai:** Server FastAPI berjalan di port `8440`, database SQLite terbentuk otomatis, dan unit test membuktikan pola benar mendapat cookie sementara 5x salah memicu HTTP `429 Too Many Requests`.

### Tahap 2: First-Run Setup Wizard & Frontend Pattern Lock UI
* **Tugas:**
  1. Bangun `pattern-lock.js`: komponen SVG 3x3 interaktif yang responsif untuk sentuhan jari & mouse, validasi minimal 5 titik, animasi getar merah saat salah, dan tombol **Stealth Mode**.
  2. Bangun halaman `setup.html` (4 langkah wizard) dan API `/api/setup/*`.
  3. Bangun sistem multi-bahasa (`i18n.js`) untuk Bahasa Indonesia dan Inggris.
* **Kriteria Selesai:** Membuka browser saat database kosong otomatis menampilkan Setup Wizard; setelah selesai, halaman utama terkunci oleh Pattern Lock overlay *glassmorphism* dan terbuka saat pola benar digambar.

### Tahap 3: Collector Hardware, Thermal, Disk SMART & Mode Demo
* **Tugas:**
  1. Bangun `host_hardware.py` untuk membaca CPU, RAM, Swap, Load, IO Delay, Network RX/TX, ping `1.1.1.1`, suhu via `sensors -j` (dengan fallback `/sys/class/hwmon`), serta kesehatan disk via `smartctl -a -j`. Pastikan setiap fungsi memiliki *try/except graceful fallback* agar tidak error di mesin tanpa sensor.
  2. Bangun `mock_generator.py` yang aktif jika `GARDUX_DEMO_MODE=true` untuk menghasilkan data simulasi realistis (suhu, daya, disk, Proxmox, dan web Cloudflare).
  3. Bangun opsional `agent/host_agent.py` agar backend yang berjalan di dalam LXC/Docker tetap bisa membaca sensor host Proxmox via HTTP + API Key.
* **Kriteria Selesai:** Endpoint hardware mengembalikan JSON lengkap baik di mode nyata maupun mode demo.

### Tahap 4: Engine Listrik (Watt, kWh, Multi-Mata Uang) & Pencatatan Persisten
* **Tugas:**
  1. Bangun `power_meter.py` yang mendukung 3 sumber daya: Smart Plug (Tasmota HTTP & MQTT), `intel-rapl`, dan Estimasi Beban CPU (Idle/Load).
  2. Bangun background scheduler 1 menit untuk menghitung kWh & biaya (Rupiah/mata uang terpilih), menyimpannya ke `metrics_minute`, dan mengagregasinya ke `energy_daily`.
  3. Buat endpoint `/api/energy/summary` (Hari Ini, Bulan Ini, Proyeksi 30 Hari) dan `/api/energy/export.csv`.
* **Kriteria Selesai:** Data kWh dan biaya tetap tersimpan setelah aplikasi di-restart, dan perubahan tarif PLN langsung berlaku untuk kalkulasi baru.

### Tahap 5: Integrasi Proxmox VE API & Kontrol Guest
* **Tugas:**
  1. Bangun `proxmox_api.py` menggunakan autentikasi API Token (`PVEAPIToken=user@realm!tokenid=secret`).
  2. Ambil metrik node (IO Delay, KSM, Storage Pools) serta daftar lengkap VM (QEMU) dan LXC beserta IP Address-nya.
  3. Implementasikan endpoint aksi cepat (`start`, `shutdown`, `reboot`) yang diproteksi sesi Pattern Lock.
* **Kriteria Selesai:** Jika mode Proxmox aktif, seluruh VM/LXC tampil lengkap dengan tombol kontrol; jika mode Generic Linux aktif, tab Proxmox tersembunyi rapi.

### Tahap 6: Cloudflare Tunnel Auto-Discovery & Resource Mapper
* **Tugas:**
  1. Bangun `cloudflare_sync.py` untuk menarik aturan `ingress` setiap 30 detik dari Cloudflare API maupun file lokal `config.yml`, lalu jalankan *async HTTP Health Check* (`httpx`) ke tiap domain untuk status kode & latency.
  2. Bangun `resource_mapper.py` untuk memetakan `IP:Port` target ke Proxmox LXC/VM, Docker Container (`docker stats`), atau OS Process (`ss`/`psutil`).
  3. Tandai domain panel GarduX sendiri dengan badge `This Panel`.
* **Kriteria Selesai:** Menambahkan subdomain baru di dashboard Cloudflare Zero Trust otomatis memunculkan kartu web baru di GarduX dalam 30 detik lengkap dengan status HTTP dan pemakaian CPU/RAM.

### Tahap 7: Frontend Cockpit Real-Time (WebSocket + Apache ECharts) & Telegram Alerts
* **Tugas:**
  1. Bangun WebSocket server `/ws/metrics` (update tiap 2 detik + heartbeat ping tiap 25 detik khusus Cloudflare).
  2. Bangun antarmuka lengkap `index.html` bergaya **Dark NOC Cockpit** dengan 6 tab sesuai Bagian 3.3, menggunakan Apache ECharts untuk gauge & grafik garis serta Alpine.js untuk reaktivitas tanpa reload.
  3. Bangun `telegram_bot.py` dengan sistem *cooldown* (15 menit per kategori agar tidak spam) untuk alert suhu, disk penuh, SMART fail, web down, dan brute-force pola.
* **Kriteria Selesai:** Seluruh gauge, grafik, status web, dan angka Watt bergerak mulus secara real-time di desktop maupun HP tanpa putus saat diakses lewat `cloudflared`.

### Tahap 8: Packaging Universal (Installer, Docker & Dokumentasi GitHub)
* **Tugas:**
  1. Buat `scripts/install.sh` yang otomatis mengecek dependensi (`python3`, `lm-sensors`, `smartmontools`), membuat venv, men-generate `APP_SECRET`, dan mendaftarkan service `systemd` (`gardux.service`).
  2. Buat `Dockerfile` dan `docker-compose.yml` dengan contoh mount `/sys/class/hwmon:ro` dan `/var/run/docker.sock:ro`.
  3. Tulis `README.md` profesional (Bahasa Inggris & Indonesia) mencakup screenshot placeholder, cara instalasi, cara buat Proxmox API Token & Cloudflare Read-Only Token, serta panduan menghubungkan GarduX ke `cloudflared`.
* **Kriteria Selesai:** Repositori bersih dari file sensitif, lolos uji jalankan di mode Demo maupun Production, dan siap `git push` ke GitHub.

---

## 8. Prompt Pengantar Siap Pakai untuk Antigravity

Salin prompt di bawah ini setelah Anda meletakkan file `PRD_GarduX.md` di root folder proyek:

> "Baca dokumen `PRD_GarduX.md` secara menyeluruh. Kita akan membangun proyek open-source **GarduX** sesuai arsitektur dan spesifikasi di dokumen tersebut. Mulai kerjakan **Tahap 1** terlebih dahulu (struktur folder, `.gitignore`, `.env.example`, `database.py`, `security.py` dengan Pattern Lock Argon2 + CF-Connecting-IP rate limiter, dan `cli.py`). Jangan melompat ke Tahap 2 sebelum Tahap 1 selesai dan terverifikasi berjalan tanpa error."