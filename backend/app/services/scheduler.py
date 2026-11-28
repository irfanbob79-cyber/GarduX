import asyncio
import logging
from datetime import datetime

from fastapi import WebSocket
from sqlalchemy import text

logger = logging.getLogger("gardux.scheduler")

from app.collectors.cloudflare_sync import sync_web_services
from app.collectors.host_hardware import collect_host_snapshot
from app.collectors.mock_generator import generate_demo_guests, generate_demo_host, generate_demo_webs
from app.collectors.power_meter import get_current_watt
from app.collectors.proxmox_api import ProxmoxClient
from app.config import settings
from app.database import async_session_factory
from app.routers.energy import load_settings_map, record_minute_sample
from app.services.telegram_bot import send_alert_with_cooldown


class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, payload: dict) -> None:
        dead: list[WebSocket] = []
        for ws in list(self.active):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


ws_manager = ConnectionManager()
_cached_webs: list[dict] = []
_cached_guests: list[dict] = []
_cached_pve_storages: list[dict] = []
_prev_web_online: dict[str, bool] = {}


async def build_metrics_payload() -> dict:
    global _cached_webs, _cached_guests, _cached_pve_storages
    async with async_session_factory() as db:
        cfg = await load_settings_map(db)
        if settings.GARDUX_DEMO_MODE:
            host = generate_demo_host()
            _cached_webs = generate_demo_webs()
            _cached_guests = generate_demo_guests()
        else:
            host = await collect_host_snapshot()
            if _cached_pve_storages:
                host["storage_pools"] = (host.get("storage_pools") or []) + _cached_pve_storages

        watt = await get_current_watt(host["cpu_percent"], cfg)
        tariff = float(cfg.get("tariff_per_kwh", "1444.70"))
        currency = cfg.get("currency", "IDR")
        symbol = cfg.get("currency_symbol", "Rp")

        today_str = datetime.now().strftime("%Y-%m-%d")
        month_prefix = datetime.now().strftime("%Y-%m")
        t_row = (await db.execute(text("SELECT total_kwh, total_cost FROM energy_daily WHERE date_str=:d"), {"d": today_str})).fetchone()
        m_row = (await db.execute(text("SELECT COALESCE(SUM(total_kwh),0), COALESCE(SUM(total_cost),0) FROM energy_daily WHERE date_str LIKE :m"), {"m": f"{month_prefix}%"})).fetchone()

    running_guests = sum(1 for g in _cached_guests if g.get("status") == "running")
    stopped_guests = sum(1 for g in _cached_guests if g.get("status") != "running")
    online_webs = sum(1 for w in _cached_webs if w.get("is_online"))
    down_webs = sum(1 for w in _cached_webs if not w.get("is_online"))

    return {
        "type": "metrics",
        "server_name": cfg.get("server_name", host.get("hostname", "GarduX")),
        "server_mode": cfg.get("server_mode", "generic"),
        "demo_mode": settings.GARDUX_DEMO_MODE,
        "host": host,
        "thermal": host.get("thermal", {}),
        "power": {
            "current_watt": watt,
            "today_kwh": round(float(t_row[0]), 4) if t_row else 0.0,
            "today_cost": round(float(t_row[1]), 2) if t_row else 0.0,
            "month_kwh": round(float(m_row[0]), 4) if m_row else 0.0,
            "month_cost": round(float(m_row[1]), 2) if m_row else 0.0,
            "currency": currency,
            "currency_symbol": symbol,
            "tariff_per_kwh": tariff,
        },
        "webs": _cached_webs,
        "webs_summary": {"online": online_webs, "down": down_webs, "total": len(_cached_webs)},
        "guests_summary": {"running": running_guests, "stopped": stopped_guests, "total": len(_cached_guests)},
    }


async def background_scheduler_loop() -> None:
    global _cached_webs, _cached_guests, _cached_pve_storages, _prev_web_online
    tick = 0
    while True:
        # 1. Every 2s: Broadcast live metrics to connected WebSocket clients
        try:
            if ws_manager.active:
                payload = await build_metrics_payload()
                await ws_manager.broadcast(payload)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("WS broadcast error: %s", exc)

        # 2. Every 25s (approx tick % 12 == 0): Cloudflare Tunnel WebSocket keep-alive ping
        try:
            if tick % 12 == 0 and ws_manager.active:
                await ws_manager.broadcast({"type": "ping"})
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("WS ping error: %s", exc)

        # 3. Every 30s (tick % 15 == 0): Sync Cloudflare webs + Proxmox guests
        if tick % 15 == 0:
            try:
                async with async_session_factory() as db:
                    cfg = await load_settings_map(db)
                    if not settings.GARDUX_DEMO_MODE:
                        try:
                            px = await ProxmoxClient.from_db(db)
                            if px:
                                _cached_guests = await px.get_guests()
                                _cached_pve_storages = await px.get_storage_pools()
                        except Exception as exc:
                            logger.warning("Proxmox sync error: %s", exc)

                        try:
                            _cached_webs = await sync_web_services(db)
                        except Exception as exc:
                            logger.warning("Cloudflare sync error: %s", exc)

                        if cfg.get("alert_web_down", "true") == "true":
                            for w in _cached_webs:
                                h = w["hostname"]
                                was_up = _prev_web_online.get(h, True)
                                is_up = bool(w["is_online"])
                                if was_up and not is_up:
                                    await send_alert_with_cooldown(
                                        db, "web_down", "critical", f"Service {h} went DOWN (HTTP {w['last_status_code']})"
                                    )
                                _prev_web_online[h] = is_up
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Sync loop error: %s", exc)

        # 4. Every 60s (tick % 30 == 0): Persist 1-minute energy/metric sample & check thresholds
        if tick % 30 == 0:
            try:
                async with async_session_factory() as db:
                    cfg = await load_settings_map(db)
                    host = generate_demo_host() if settings.GARDUX_DEMO_MODE else await collect_host_snapshot()
                    watt = await get_current_watt(host["cpu_percent"], cfg)
                    tariff = float(cfg.get("tariff_per_kwh", "1444.70"))
                    currency = cfg.get("currency", "IDR")
                    cpu_temp = host.get("thermal", {}).get("cpu_package_c")
                    await record_minute_sample(
                        db=db,
                        cpu_percent=host["cpu_percent"],
                        ram_percent=host["ram_percent"],
                        io_delay=host["io_delay"],
                        cpu_temp_c=cpu_temp,
                        power_watt=watt,
                        rx_mbps=host["rx_mbps"],
                        tx_mbps=host["tx_mbps"],
                        tariff_per_kwh=tariff,
                        currency=currency,
                    )
                    temp_limit = float(cfg.get("alert_cpu_temp_c", "75"))
                    if cpu_temp is not None and cpu_temp > temp_limit:
                        await send_alert_with_cooldown(
                            db, "thermal", "warning", f"CPU temperature reached {cpu_temp}°C (threshold {temp_limit}°C)"
                        )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Energy/metric persistence error: %s", exc)

        tick += 1
        await asyncio.sleep(2)
