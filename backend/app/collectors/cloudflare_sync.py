import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import yaml
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.mock_generator import generate_demo_webs
from app.collectors.proxmox_api import ProxmoxClient
from app.collectors.resource_mapper import map_service_resource, parse_host_port
from app.config import settings
from app.security import decrypt_value


async def fetch_cloudflare_ingress(db: AsyncSession) -> list[dict]:
    res = await db.execute(text("SELECT key, value, is_encrypted FROM settings"))
    cfg: dict[str, str] = {}
    for k, v, is_enc in res.fetchall():
        cfg[k] = decrypt_value(v) if is_enc else v

    token = cfg.get("cf_api_token", "")
    account_id = cfg.get("cf_account_id", "")
    tunnel_id = cfg.get("cf_tunnel_id", "")
    config_path = cfg.get("cf_config_path", "/etc/cloudflared/config.yml")

    ingress_rules: list[dict] = []
    if token and account_id and tunnel_id:
        url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/cfd_tunnel/{tunnel_id}/configurations"
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                r = await client.get(url, headers={"Authorization": f"Bearer {token}"})
                if r.status_code == 200:
                    data = r.json().get("result", {}).get("config", {})
                    ingress_rules = data.get("ingress", []) or []
        except Exception:
            ingress_rules = []

    if not ingress_rules and config_path and Path(config_path).exists():
        try:
            parsed = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
            ingress_rules = parsed.get("ingress", []) or []
        except Exception:
            ingress_rules = []

    return [
        {"hostname": r["hostname"], "service": r["service"]}
        for r in ingress_rules
        if isinstance(r, dict) and r.get("hostname") and r.get("service")
    ]


async def check_http_health(target_service: str, hostname: str) -> tuple[int, bool, float]:
    url = target_service if target_service.startswith("http") else f"https://{hostname}"
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(verify=False, timeout=5.0, follow_redirects=False) as client:
            resp = await client.get(url, headers={"Host": hostname})
            latency = round((time.monotonic() - start) * 1000.0, 1)
            is_online = 100 <= resp.status_code < 500
            return resp.status_code, is_online, latency
    except Exception:
        latency = round((time.monotonic() - start) * 1000.0, 1)
        return 0, False, latency


async def sync_web_services(db: AsyncSession, current_host: str = "") -> list[dict]:
    if settings.GARDUX_DEMO_MODE:
        return generate_demo_webs()

    entries = await fetch_cloudflare_ingress(db)
    px_client = await ProxmoxClient.from_db(db)
    guests = await px_client.get_guests() if px_client else []

    results: list[dict] = []
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    for entry in entries:
        hostname = entry["hostname"]
        target = entry["service"]
        code, is_online, latency = await check_http_health(target, hostname)
        mapped = await map_service_resource(target, guests)
        _, port = parse_host_port(target)
        is_this_panel = (current_host and current_host.split(":")[0] == hostname) or (port == settings.GARDUX_PORT)

        await db.execute(
            text(
                "INSERT INTO web_services "
                "(hostname, target_service, source_type, source_id, last_status_code, is_online, latency_ms, "
                "last_cpu_percent, last_ram_mb, last_ram_limit_mb, last_checked_at) "
                "VALUES (:h, :t, :st, :sid, :code, :on, :lat, :cpu, :ram, :rl, :ts) "
                "ON CONFLICT(hostname) DO UPDATE SET "
                "target_service=:t, source_type=:st, source_id=:sid, last_status_code=:code, is_online=:on, "
                "latency_ms=:lat, last_cpu_percent=:cpu, last_ram_mb=:ram, last_ram_limit_mb=:rl, last_checked_at=:ts"
            ),
            {
                "h": hostname,
                "t": target,
                "st": mapped["source_type"],
                "sid": mapped["source_id"],
                "code": code,
                "on": 1 if is_online else 0,
                "lat": latency,
                "cpu": mapped["cpu_percent"],
                "ram": mapped["ram_mb"],
                "rl": mapped["ram_limit_mb"],
                "ts": now_str,
            },
        )
        results.append(
            {
                "hostname": hostname,
                "target_service": target,
                "source_type": mapped["source_type"],
                "source_id": mapped["source_id"],
                "location": mapped["location"],
                "last_status_code": code,
                "is_online": is_online,
                "latency_ms": latency,
                "last_cpu_percent": mapped["cpu_percent"],
                "last_ram_mb": mapped["ram_mb"],
                "last_ram_limit_mb": mapped["ram_limit_mb"],
                "is_this_panel": is_this_panel,
            }
        )

    await db.commit()
    return results
