import math
import time


def _osc(base: float, amp: float, period_s: float = 30.0, phase: float = 0.0) -> float:
    return round(base + amp * math.sin((time.time() / period_s) * 2 * math.pi + phase), 1)


def generate_demo_host() -> dict:
    cpu = max(5.0, min(95.0, _osc(34.0, 14.0, 24.0)))
    temp = max(35.0, min(82.0, _osc(51.0, 6.5, 40.0, 0.8)))
    return {
        "hostname": "pve-gardux-demo",
        "os": "Linux 6.8.12-pve (Demo)",
        "cpu_percent": cpu,
        "cpu_cores": 8,
        "ram_percent": _osc(58.4, 3.2, 60.0),
        "ram_used_mb": 18688.0,
        "ram_total_mb": 32768.0,
        "swap_percent": 4.2,
        "io_delay": max(0.1, _osc(1.4, 0.9, 18.0)),
        "load_1m": round(cpu / 22.0, 2),
        "uptime_seconds": 1_245_600 + int(time.time()) % 10000,
        "rx_mbps": max(0.5, _osc(42.5, 25.0, 15.0)),
        "tx_mbps": max(0.2, _osc(18.2, 11.0, 20.0, 1.2)),
        "ping_ms": max(3.0, _osc(11.4, 2.5, 12.0)),
        "storage_pools": [
            {"mount": "/", "device": "/dev/nvme0n1p2", "fstype": "ext4", "total_gb": 120.0, "used_gb": 48.6, "percent": 40.5},
            {"mount": "/mnt/pve/nvme-pool", "device": "/dev/nvme1n1", "fstype": "zfs", "total_gb": 950.0, "used_gb": 512.0, "percent": 53.9},
        ],
        "thermal": {
            "available": True,
            "cpu_package_c": temp,
            "cores_c": [
                {"name": "Core 0", "temp_c": round(temp - 1.5, 1)},
                {"name": "Core 1", "temp_c": round(temp - 0.8, 1)},
                {"name": "Core 2", "temp_c": round(temp - 2.1, 1)},
                {"name": "Core 3", "temp_c": round(temp - 1.0, 1)},
            ],
            "motherboard_c": 38.5,
            "fans_rpm": [{"name": "CPU Fan", "rpm": 1480}, {"name": "Chassis Fan 1", "rpm": 960}],
        },
        "services": [
            {"name": "pveproxy", "status": "active"},
            {"name": "pvedaemon", "status": "active"},
            {"name": "sshd", "status": "active"},
            {"name": "cloudflared", "status": "active"},
            {"name": "docker", "status": "active"},
            {"name": "nut-client", "status": "active"},
        ],
    }


def generate_demo_disks() -> list[dict]:
    return [
        {
            "device": "/dev/nvme0n1",
            "model": "Samsung SSD 980 PRO 1TB",
            "temp_c": int(_osc(41, 2, 50)),
            "smart_status": "PASSED",
            "wearout_pct": 6,
            "power_on_hours": 8420,
            "bad_sectors": 0,
        },
        {
            "device": "/dev/sda",
            "model": "Crucial MX500 2TB",
            "temp_c": int(_osc(36, 1.5, 60)),
            "smart_status": "PASSED",
            "wearout_pct": 12,
            "power_on_hours": 14210,
            "bad_sectors": 0,
        },
    ]


def generate_demo_power_watt() -> float:
    return max(24.0, _osc(56.5, 18.0, 24.0))


def generate_demo_guests() -> list[dict]:
    return [
        {"vmid": 100, "name": "nginx-proxy", "type": "lxc", "status": "running", "ip": "192.168.123.10", "cpu": _osc(6.2, 3.0, 20), "mem_mb": 420, "maxmem_mb": 1024, "disk_gb": 4.2, "uptime": 842100},
        {"vmid": 102, "name": "gardux-panel", "type": "lxc", "status": "running", "ip": "192.168.123.12", "cpu": _osc(3.1, 1.2, 25), "mem_mb": 78, "maxmem_mb": 512, "disk_gb": 2.1, "uptime": 612000},
        {"vmid": 105, "name": "app-backend", "type": "qemu", "status": "running", "ip": "192.168.123.25", "cpu": _osc(24.5, 10.0, 18), "mem_mb": 6144, "maxmem_mb": 8192, "disk_gb": 48.0, "uptime": 412500},
        {"vmid": 108, "name": "staging-db", "type": "lxc", "status": "stopped", "ip": "192.168.123.30", "cpu": 0.0, "mem_mb": 0, "maxmem_mb": 2048, "disk_gb": 12.0, "uptime": 0},
    ]


def generate_demo_webs() -> list[dict]:
    return [
        {
            "hostname": "gardux.example.com",
            "target_service": "http://192.168.123.12:8440",
            "source_type": "proxmox_lxc",
            "source_id": "102",
            "location": "LXC 102 • :8440",
            "last_status_code": 200,
            "is_online": True,
            "latency_ms": max(2.0, _osc(8.4, 3.0, 15)),
            "last_cpu_percent": _osc(3.1, 1.2, 25),
            "last_ram_mb": 78.0,
            "last_ram_limit_mb": 512.0,
            "is_this_panel": True,
        },
        {
            "hostname": "api.example.com",
            "target_service": "http://192.168.123.25:8080",
            "source_type": "proxmox_vm",
            "source_id": "105",
            "location": "VM 105 • :8080",
            "last_status_code": 200,
            "is_online": True,
            "latency_ms": max(5.0, _osc(24.2, 7.0, 20)),
            "last_cpu_percent": _osc(24.5, 10.0, 18),
            "last_ram_mb": 6144.0,
            "last_ram_limit_mb": 8192.0,
            "is_this_panel": False,
        },
        {
            "hostname": "grafana.example.com",
            "target_service": "http://192.168.123.10:3000",
            "source_type": "docker",
            "source_id": "grafana-prod",
            "location": "Docker • :3000",
            "last_status_code": 200,
            "is_online": True,
            "latency_ms": max(4.0, _osc(16.1, 4.5, 22)),
            "last_cpu_percent": _osc(8.4, 2.5, 28),
            "last_ram_mb": 312.0,
            "last_ram_limit_mb": 1024.0,
            "is_this_panel": False,
        },
    ]
