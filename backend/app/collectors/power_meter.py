import json
import time
from pathlib import Path

import httpx

from app.collectors.mock_generator import generate_demo_power_watt
from app.config import settings

_rapl_last = {"energy_uj": None, "ts": 0.0}
_mqtt_cache = {"watt": None, "ts": 0.0}


def _extract_json_key(payload: dict, key_path: str) -> float | None:
    cur = payload
    for part in key_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    try:
        return float(cur)
    except (TypeError, ValueError):
        return None


async def read_tasmota_watt(url: str) -> float | None:
    if not url:
        return None
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.get(url)
            if resp.status_code == 200:
                data = resp.json()
                power = (
                    data.get("StatusSNS", {}).get("ENERGY", {}).get("Power")
                    or data.get("ENERGY", {}).get("Power")
                )
                if power is not None:
                    return float(power)
    except Exception:
        return None
    return None


def read_intel_rapl_watt(base_overhead_watt: float = 18.0) -> float | None:
    global _rapl_last
    rapl_path = Path("/sys/class/powercap/intel-rapl/intel-rapl:0/energy_uj")
    if not rapl_path.exists():
        return None
    try:
        energy_uj = int(rapl_path.read_text().strip())
        now = time.monotonic()
        if _rapl_last["energy_uj"] is None or now <= _rapl_last["ts"]:
            _rapl_last = {"energy_uj": energy_uj, "ts": now}
            return None
        dt = now - _rapl_last["ts"]
        delta_uj = energy_uj - _rapl_last["energy_uj"]
        _rapl_last = {"energy_uj": energy_uj, "ts": now}
        if delta_uj < 0:
            return None
        pkg_watt = (delta_uj / 1_000_000.0) / max(0.1, dt)
        return round(pkg_watt + base_overhead_watt, 2)
    except Exception:
        return None


def estimate_cpu_watt(cpu_percent: float, idle_watt: float = 25.0, full_load_watt: float = 95.0) -> float:
    ratio = max(0.0, min(1.0, cpu_percent / 100.0))
    return round(idle_watt + ratio * max(0.0, full_load_watt - idle_watt), 2)


async def get_current_watt(cpu_percent: float, cfg: dict) -> float:
    if settings.GARDUX_DEMO_MODE:
        return generate_demo_power_watt()

    source = cfg.get("power_source", "estimator")
    if source == "smart_plug":
        tasmota_url = cfg.get("tasmota_url", "")
        if tasmota_url:
            w = await read_tasmota_watt(tasmota_url)
            if w is not None:
                return round(w, 2)
        if _mqtt_cache["watt"] is not None and (time.time() - _mqtt_cache["ts"]) < 60:
            return round(float(_mqtt_cache["watt"]), 2)
    elif source == "rapl":
        overhead = float(cfg.get("rapl_base_overhead_watt", 18.0))
        w = read_intel_rapl_watt(overhead)
        if w is not None:
            return w

    idle = float(cfg.get("idle_watt", 25.0))
    full = float(cfg.get("full_load_watt", 95.0))
    return estimate_cpu_watt(cpu_percent, idle_watt=idle, full_load_watt=full)


def calculate_minute_energy_and_cost(avg_watt_1m: float, tariff_per_kwh: float) -> tuple[float, float]:
    kwh_1m = (avg_watt_1m * (1.0 / 60.0)) / 1000.0
    cost_1m = kwh_1m * tariff_per_kwh
    return round(kwh_1m, 8), round(cost_1m, 6)
