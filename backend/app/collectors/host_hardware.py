import asyncio
import json
import os
import platform
import shutil
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path

import httpx
import psutil

from app.config import settings

_last_net = {"rx_bytes": 0, "tx_bytes": 0, "ts": 0.0}


def _run_cmd_json(cmd: list[str], timeout: float = 3.0) -> dict | list | None:
    if not shutil.which(cmd[0]):
        return None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if proc.returncode in (0, 4) and proc.stdout.strip():
            return json.loads(proc.stdout)
    except Exception:
        return None
    return None


def _is_valid_temp(val: float) -> bool:
    """Filter out disconnected/invalid sensor readings such as -128C or >= 120C."""
    return 1.0 <= val < 120.0


def get_thermal_metrics() -> dict:
    """Read CPU package, per-core, motherboard temps, fan RPMs, and voltages with graceful fallback."""
    result = {
        "available": False,
        "cpu_package_c": None,
        "cores_c": [],
        "motherboard_c": None,
        "other_temps": [],
        "fans_rpm": [],
        "voltages": [],
    }

    # 1. Try lm-sensors (`sensors -j`)
    data = _run_cmd_json(["sensors", "-j"])
    if isinstance(data, dict):
        for chip_name, chip_data in data.items():
            if not isinstance(chip_data, dict):
                continue
            chip_lower = chip_name.lower()
            for feat_name, feat_vals in chip_data.items():
                if not isinstance(feat_vals, dict):
                    continue
                lower_feat = feat_name.lower()
                # Ignore intrusion / alarm features
                if "intrusion" in lower_feat or "alarm" in lower_feat:
                    continue
                for sub_k, sub_v in feat_vals.items():
                    if not isinstance(sub_v, (int, float)):
                        continue
                    if sub_k.endswith("_input") and "temp" in sub_k:
                        val_c = round(float(sub_v), 1)
                        if not _is_valid_temp(val_c):
                            continue
                        result["available"] = True
                        if "package" in lower_feat or "tctl" in lower_feat or "tdie" in lower_feat:
                            result["cpu_package_c"] = val_c
                        elif "core" in lower_feat:
                            result["cores_c"].append({"name": feat_name, "temp_c": val_c})
                        else:
                            if result["motherboard_c"] is None and (
                                "systin" in lower_feat or "acpitz" in chip_lower or "pch" in lower_feat or "it86" in chip_lower
                            ):
                                result["motherboard_c"] = val_c
                            short_chip = chip_name.split("-")[0]
                            result["other_temps"].append({"name": f"{short_chip} {feat_name}", "temp_c": val_c})
                    elif sub_k.endswith("_input") and "fan" in sub_k:
                        rpm = int(sub_v)
                        if rpm > 0:
                            short_chip = chip_name.split("-")[0]
                            result["fans_rpm"].append({"name": f"{short_chip} {feat_name}", "rpm": rpm})
                    elif sub_k.endswith("_input") and (sub_k.startswith("in") or "3vsb" in lower_feat or "vbat" in lower_feat):
                        result["voltages"].append({"name": feat_name, "volts": round(float(sub_v), 3)})

    # 2. Fallback to /sys/class/hwmon for temps and fans
    if Path("/sys/class/hwmon").exists():
        seen_fans = {f["name"] for f in result["fans_rpm"]}
        for hwmon in Path("/sys/class/hwmon").iterdir():
            chip_label = ""
            name_file = hwmon / "name"
            if name_file.exists():
                try:
                    chip_label = name_file.read_text().strip()
                except Exception:
                    pass

            if result["cpu_package_c"] is None:
                for temp_file in hwmon.glob("temp*_input"):
                    try:
                        val_c = int(temp_file.read_text().strip()) / 1000.0
                        if _is_valid_temp(val_c):
                            result["available"] = True
                            if result["cpu_package_c"] is None or val_c > result["cpu_package_c"]:
                                result["cpu_package_c"] = round(val_c, 1)
                    except Exception:
                        continue

            if not result["fans_rpm"]:
                for fan_file in hwmon.glob("fan*_input"):
                    try:
                        rpm = int(fan_file.read_text().strip())
                        if rpm <= 0:
                            continue
                        label_file = hwmon / fan_file.name.replace("_input", "_label")
                        fan_name = label_file.read_text().strip() if label_file.exists() else f"{chip_label or hwmon.name} {fan_file.stem.replace('_input', '')}"
                        if fan_name not in seen_fans:
                            result["fans_rpm"].append({"name": fan_name, "rpm": rpm})
                            seen_fans.add(fan_name)
                    except Exception:
                        continue

    # 3. Fallback to psutil.sensors_temperatures and psutil.sensors_fans
    if result["cpu_package_c"] is None and hasattr(psutil, "sensors_temperatures"):
        try:
            temps = psutil.sensors_temperatures() or {}
            for _, entries in temps.items():
                for entry in entries:
                    if entry.current and _is_valid_temp(float(entry.current)):
                        result["available"] = True
                        if result["cpu_package_c"] is None or entry.current > result["cpu_package_c"]:
                            result["cpu_package_c"] = round(float(entry.current), 1)
        except Exception:
            pass

    if not result["fans_rpm"] and hasattr(psutil, "sensors_fans"):
        try:
            fans = psutil.sensors_fans() or {}
            for chip, entries in fans.items():
                for entry in entries:
                    if int(entry.current) > 0:
                        result["fans_rpm"].append({"name": entry.label or chip, "rpm": int(entry.current)})
        except Exception:
            pass

    if result["cpu_package_c"] is None and result["cores_c"]:
        result["cpu_package_c"] = max(c["temp_c"] for c in result["cores_c"])

    return result


def get_disk_smart_info() -> list[dict]:
    """Read SMART health via smartctl -a -j with graceful fallback."""
    disks: list[dict] = []
    scan = _run_cmd_json(["smartctl", "--scan-open", "-j"])
    devices: list[dict] = []
    if isinstance(scan, dict) and isinstance(scan.get("devices"), list):
        devices = scan["devices"]

    for dev in devices:
        dev_name = dev.get("name")
        if not dev_name:
            continue
        cmd = ["smartctl", "-a", "-j"]
        if dev.get("type"):
            cmd.extend(["-d", dev["type"]])
        cmd.append(dev_name)
        info = _run_cmd_json(cmd, timeout=5.0)
        if not isinstance(info, dict):
            continue

        smart_passed = bool(info.get("smart_status", {}).get("passed", True))
        temp_c = info.get("temperature", {}).get("current")
        power_on_hours = info.get("power_on_time", {}).get("hours")
        model = info.get("model_name") or info.get("scsi_model_name") or dev_name

        wearout_pct = None
        reallocated = 0
        nvme_log = info.get("nvme_smart_health_information_log")
        if isinstance(nvme_log, dict):
            wearout_pct = nvme_log.get("percentage_used")
            if temp_c is None and nvme_log.get("temperature"):
                temp_c = nvme_log.get("temperature")

        ata_attrs = info.get("ata_smart_attributes", {}).get("table", [])
        for attr in ata_attrs:
            aid = attr.get("id")
            if aid in (5, 197, 198):
                reallocated += int(attr.get("raw", {}).get("value", 0))
            elif aid in (177, 231, 233) and wearout_pct is None:
                val = attr.get("value")
                if isinstance(val, int) and 0 <= val <= 100:
                    wearout_pct = max(0, 100 - val)

        disks.append(
            {
                "device": dev_name,
                "model": model,
                "temp_c": temp_c,
                "smart_status": "PASSED" if smart_passed else "FAILED",
                "wearout_pct": wearout_pct,
                "power_on_hours": power_on_hours,
                "bad_sectors": reallocated,
            }
        )
    return disks


PSEUDO_FSTYPES = {
    "squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs", "devpts",
    "cgroup", "cgroup2", "pstore", "securityfs", "debugfs", "tracefs",
    "hugetlbfs", "mqueue", "rpc_pipefs", "configfs", "efivarfs", "binfmt_misc",
    "bpf", "nsfs", "autofs", "fuse.lxcfs", "fusectl", "ramfs",
}


def get_storage_pools() -> list[dict]:
    pools = []
    seen = set()
    for part in psutil.disk_partitions(all=True):
        if part.mountpoint in seen:
            continue
        if part.fstype in PSEUDO_FSTYPES or part.fstype.startswith("fuse.portal"):
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
            if usage.total == 0:
                continue
            seen.add(part.mountpoint)
            pools.append(
                {
                    "mount": part.mountpoint,
                    "device": part.device,
                    "fstype": part.fstype,
                    "total_gb": round(usage.total / (1024**3), 2),
                    "used_gb": round(usage.used / (1024**3), 2),
                    "free_gb": round(usage.free / (1024**3), 2),
                    "percent": round(usage.percent, 1),
                }
            )
        except Exception:
            continue
    return pools


def get_block_devices() -> list[dict]:
    """Read all physical disks and partitions via lsblk -J -b."""
    data = _run_cmd_json(["lsblk", "-J", "-b", "-o", "NAME,MODEL,SIZE,TYPE,MOUNTPOINT,FSTYPE"])
    if not isinstance(data, dict):
        return []
    devices: list[dict] = []

    def _walk(nodes: list[dict], parent_model: str = "") -> None:
        for n in nodes:
            name = n.get("name", "")
            model = (n.get("model") or parent_model or "").strip()
            size_bytes = int(n.get("size") or 0)
            dtype = n.get("type", "")
            if dtype in ("disk", "part", "lvm", "crypt", "raid"):
                devices.append(
                    {
                        "name": f"/dev/{name}",
                        "type": dtype,
                        "model": model or "-",
                        "size_gb": round(size_bytes / (1024**3), 2),
                        "fstype": n.get("fstype") or "-",
                        "mountpoint": n.get("mountpoint") or "-",
                    }
                )
            if isinstance(n.get("children"), list):
                _walk(n["children"], model)

    _walk(data.get("blockdevices", []))
    return devices


def get_network_mbps() -> tuple[float, float]:
    global _last_net
    now = time.monotonic()
    counters = psutil.net_io_counters()
    rx_bytes = counters.bytes_recv
    tx_bytes = counters.bytes_sent

    if _last_net["ts"] == 0.0:
        _last_net = {"rx_bytes": rx_bytes, "tx_bytes": tx_bytes, "ts": now}
        return 0.0, 0.0

    dt = max(0.1, now - _last_net["ts"])
    rx_mbps = max(0.0, ((rx_bytes - _last_net["rx_bytes"]) * 8) / (dt * 1_000_000))
    tx_mbps = max(0.0, ((tx_bytes - _last_net["tx_bytes"]) * 8) / (dt * 1_000_000))
    _last_net = {"rx_bytes": rx_bytes, "tx_bytes": tx_bytes, "ts": now}
    return round(rx_mbps, 2), round(tx_mbps, 2)


async def ping_host_ms(host: str = "1.1.1.1") -> float | None:
    is_win = platform.system().lower() == "windows"
    cmd = ["ping", "-n", "1", "-w", "1000", host] if is_win else ["ping", "-c", "1", "-W", "1", host]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.0)
        text = stdout.decode(errors="ignore")
        for token in text.split():
            if token.startswith("time=") or token.startswith("time<"):
                val = token.split("=", 1)[-1].split("<", 1)[-1].replace("ms", "")
                return round(float(val), 1)
    except Exception:
        return None
    return None


def get_critical_services_status() -> list[dict]:
    services = ["pveproxy", "pvedaemon", "sshd", "cloudflared", "docker", "nut-client"]
    if platform.system().lower() != "linux" or not shutil.which("systemctl"):
        return [{"name": s, "status": "standby"} for s in services]

    out = []
    for svc in services:
        try:
            proc = subprocess.run(
                ["systemctl", "is-active", svc],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            st = proc.stdout.strip() or "inactive"
            out.append({"name": svc, "status": "active" if st == "active" else "inactive"})
        except Exception:
            out.append({"name": svc, "status": "unknown"})
    return out


def _get_cpu_model() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        try:
            for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
        except Exception:
            pass
    return platform.processor() or platform.machine() or "Unknown CPU"


def _get_ip_addresses() -> list[dict]:
    ips: list[dict] = []
    try:
        for iface, addrs in psutil.net_if_addrs().items():
            if iface == "lo" or iface.startswith("veth") or iface.startswith("fw"):
                continue
            for a in addrs:
                if a.family == socket.AF_INET and not a.address.startswith("127."):
                    ips.append({"interface": iface, "ip": a.address})
    except Exception:
        pass
    return ips


async def collect_host_snapshot() -> dict:
    # If standalone host agent is configured, query it first
    if settings.GARDUX_AGENT_URL:
        try:
            headers = {"X-Agent-Key": settings.GARDUX_AGENT_KEY} if settings.GARDUX_AGENT_KEY else {}
            async with httpx.AsyncClient(timeout=2.5) as client:
                r = await client.get(f"{settings.GARDUX_AGENT_URL.rstrip('/')}/metrics/host", headers=headers)
                if r.status_code == 200:
                    return r.json()
        except Exception:
            pass

    cpu_pct = round(psutil.cpu_percent(interval=None), 1)
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    cpu_times = psutil.cpu_times_percent(interval=None)
    io_delay = round(float(getattr(cpu_times, "iowait", 0.0)), 1)
    load_avg = list(os.getloadavg()) if hasattr(os, "getloadavg") else [0.0, 0.0, 0.0]
    rx_mbps, tx_mbps = get_network_mbps()
    ping_ms = await ping_host_ms("1.1.1.1")
    thermal = get_thermal_metrics()
    boot_ts = psutil.boot_time()
    freq = psutil.cpu_freq()

    return {
        "hostname": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "architecture": platform.machine(),
        "cpu_model": _get_cpu_model(),
        "cpu_percent": cpu_pct,
        "cpu_cores": psutil.cpu_count(logical=True) or 1,
        "cpu_cores_physical": psutil.cpu_count(logical=False) or 1,
        "cpu_freq_mhz": round(freq.current, 0) if freq else None,
        "ram_percent": round(vm.percent, 1),
        "ram_used_mb": round(vm.used / (1024**2), 1),
        "ram_total_mb": round(vm.total / (1024**2), 1),
        "ram_used_gb": round(vm.used / (1024**3), 2),
        "ram_total_gb": round(vm.total / (1024**3), 2),
        "swap_percent": round(swap.percent, 1),
        "swap_used_gb": round(swap.used / (1024**3), 2),
        "swap_total_gb": round(swap.total / (1024**3), 2),
        "io_delay": io_delay,
        "load_1m": round(load_avg[0], 2),
        "load_5m": round(load_avg[1], 2),
        "load_15m": round(load_avg[2], 2),
        "uptime_seconds": int(time.time() - boot_ts),
        "boot_time": datetime.fromtimestamp(boot_ts).strftime("%Y-%m-%d %H:%M:%S"),
        "processes_count": len(psutil.pids()),
        "ip_addresses": _get_ip_addresses(),
        "rx_mbps": rx_mbps,
        "tx_mbps": tx_mbps,
        "ping_ms": ping_ms,
        "storage_pools": get_storage_pools(),
        "thermal": thermal,
        "services": get_critical_services_status(),
    }
