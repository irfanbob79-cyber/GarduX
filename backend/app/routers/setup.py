import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as app_settings
from app.database import get_db
from app.security import encrypt_value, get_client_ip, hash_pattern, set_session_cookie

router = APIRouter(prefix="/api/setup", tags=["setup"])


class SetupCompleteRequest(BaseModel):
    language: Literal["id", "en"] = "id"
    pattern: list[int] = Field(..., min_length=5, max_length=9)
    session_ttl_hours: int = Field(default=24, ge=1, le=168)
    behind_cloudflare: bool = True

    server_mode: Literal["proxmox", "generic"] = "generic"
    server_name: str = "GarduX-Node"
    proxmox_url: str = ""
    proxmox_node: str = "pve"
    proxmox_token_id: str = ""
    proxmox_token_secret: str = ""
    proxmox_verify_ssl: bool = False

    currency: str = "IDR"
    currency_symbol: str = "Rp"
    tariff_per_kwh: float = 1444.70
    power_source: Literal["smart_plug", "rapl", "estimator"] = "estimator"
    tasmota_url: str = ""
    mqtt_host: str = ""
    mqtt_port: int = 1883
    mqtt_topic: str = ""
    mqtt_json_key: str = "ENERGY.Power"
    rapl_base_overhead_watt: float = 18.0
    idle_watt: float = 25.0
    full_load_watt: float = 95.0

    cf_api_token: str = ""
    cf_account_id: str = ""
    cf_tunnel_id: str = ""
    cf_config_path: str = "/etc/cloudflared/config.yml"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


async def _upsert_setting(db: AsyncSession, key: str, value: str, is_encrypted: bool = False) -> None:
    stored = encrypt_value(value) if (is_encrypted and value) else value
    await db.execute(
        text(
            "INSERT INTO settings (key, value, is_encrypted, updated_at) "
            "VALUES (:k, :v, :enc, CURRENT_TIMESTAMP) "
            "ON CONFLICT(key) DO UPDATE SET value = :v, is_encrypted = :enc, updated_at = CURRENT_TIMESTAMP"
        ),
        {"k": key, "v": stored, "enc": 1 if (is_encrypted and value) else 0},
    )


@router.get("/status")
async def setup_status(db: AsyncSession = Depends(get_db)):
    res = await db.execute(text("SELECT id FROM auth_config WHERE id = 1"))
    completed = res.fetchone() is not None
    lang = "id"
    if completed:
        lang_res = await db.execute(text("SELECT value FROM settings WHERE key = 'language'"))
        lang_row = lang_res.fetchone()
        if lang_row:
            lang = lang_row[0]
    return {
        "setup_completed": completed,
        "demo_mode": app_settings.GARDUX_DEMO_MODE,
        "language": lang,
    }


@router.post("/complete")
async def setup_complete(
    payload: SetupCompleteRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    existing = await db.execute(text("SELECT id FROM auth_config WHERE id = 1"))
    if existing.fetchone() is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Setup has already been completed",
        )

    try:
        pattern_hash = hash_pattern(payload.pattern)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    await db.execute(
        text(
            "INSERT INTO auth_config (id, pattern_hash, session_ttl_hours, behind_cloudflare) "
            "VALUES (1, :h, :ttl, :cf)"
        ),
        {
            "h": pattern_hash,
            "ttl": payload.session_ttl_hours,
            "cf": 1 if payload.behind_cloudflare else 0,
        },
    )

    plain_settings = {
        "is_setup_completed": "true",
        "language": payload.language,
        "server_mode": payload.server_mode,
        "server_name": payload.server_name,
        "proxmox_url": payload.proxmox_url,
        "proxmox_node": payload.proxmox_node,
        "proxmox_token_id": payload.proxmox_token_id,
        "proxmox_verify_ssl": json.dumps(payload.proxmox_verify_ssl),
        "currency": payload.currency,
        "currency_symbol": payload.currency_symbol,
        "tariff_per_kwh": str(payload.tariff_per_kwh),
        "power_source": payload.power_source,
        "tasmota_url": payload.tasmota_url,
        "mqtt_host": payload.mqtt_host,
        "mqtt_port": str(payload.mqtt_port),
        "mqtt_topic": payload.mqtt_topic,
        "mqtt_json_key": payload.mqtt_json_key,
        "rapl_base_overhead_watt": str(payload.rapl_base_overhead_watt),
        "idle_watt": str(payload.idle_watt),
        "full_load_watt": str(payload.full_load_watt),
        "cf_account_id": payload.cf_account_id,
        "cf_tunnel_id": payload.cf_tunnel_id,
        "cf_config_path": payload.cf_config_path,
        "telegram_chat_id": payload.telegram_chat_id,
        "alert_cpu_temp_c": "75",
        "alert_disk_usage_pct": "85",
        "alert_smart_fail": "true",
        "alert_web_down": "true",
        "alert_bruteforce": "true",
    }

    for k, v in plain_settings.items():
        await _upsert_setting(db, k, v, is_encrypted=False)

    encrypted_settings = {
        "proxmox_token_secret": payload.proxmox_token_secret,
        "cf_api_token": payload.cf_api_token,
        "telegram_bot_token": payload.telegram_bot_token,
    }
    for k, v in encrypted_settings.items():
        await _upsert_setting(db, k, v, is_encrypted=True)

    await db.commit()

    client_ip = get_client_ip(request, behind_cloudflare=payload.behind_cloudflare)
    set_session_cookie(response, request, client_ip, ttl_hours=payload.session_ttl_hours)
    return {"ok": True, "setup_completed": True}
