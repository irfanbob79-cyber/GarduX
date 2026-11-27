from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.security import encrypt_value
from app.services.telegram_bot import send_test_alert

router = APIRouter(tags=["settings"])

ENCRYPTED_KEYS = {"proxmox_token_secret", "cf_api_token", "telegram_bot_token"}
MASKED_VALUE = "********"


class SettingsUpdateRequest(BaseModel):
    updates: dict[str, str | int | float | bool]


@router.get("/api/settings")
async def get_settings(db: AsyncSession = Depends(get_db)):
    res = await db.execute(text("SELECT key, value, is_encrypted FROM settings"))
    out: dict[str, str] = {}
    for k, v, is_enc in res.fetchall():
        if is_enc:
            out[k] = MASKED_VALUE if v else ""
        else:
            out[k] = v
    return {"settings": out}


@router.put("/api/settings")
async def update_settings(payload: SettingsUpdateRequest, db: AsyncSession = Depends(get_db)):
    for k, raw_v in payload.updates.items():
        val_str = str(raw_v)
        if k in ENCRYPTED_KEYS:
            if val_str == MASKED_VALUE:
                continue
            stored = encrypt_value(val_str) if val_str else ""
            is_enc = 1 if val_str else 0
        else:
            stored = val_str
            is_enc = 0

        await db.execute(
            text(
                "INSERT INTO settings (key, value, is_encrypted, updated_at) "
                "VALUES (:k, :v, :enc, CURRENT_TIMESTAMP) "
                "ON CONFLICT(key) DO UPDATE SET value = :v, is_encrypted = :enc, updated_at = CURRENT_TIMESTAMP"
            ),
            {"k": k, "v": stored, "enc": is_enc},
        )
    await db.commit()
    return {"ok": True}


@router.get("/api/alerts/logs")
async def get_alert_logs(db: AsyncSession = Depends(get_db)):
    alerts_res = await db.execute(
        text("SELECT id, severity, category, message, notified_telegram, created_at FROM alert_logs ORDER BY id DESC LIMIT 50")
    )
    auth_res = await db.execute(
        text("SELECT id, ip_address, success, user_agent, attempted_at FROM auth_attempts ORDER BY id DESC LIMIT 30")
    )
    return {
        "alerts": [
            {
                "id": r[0],
                "severity": r[1],
                "category": r[2],
                "message": r[3],
                "notified_telegram": bool(r[4]),
                "created_at": r[5],
            }
            for r in alerts_res.fetchall()
        ],
        "auth_attempts": [
            {
                "id": r[0],
                "ip_address": r[1],
                "success": bool(r[2]),
                "user_agent": r[3],
                "attempted_at": r[4],
            }
            for r in auth_res.fetchall()
        ],
    }


@router.post("/api/alerts/test-telegram")
async def test_telegram(db: AsyncSession = Depends(get_db)):
    ok, msg = await send_test_alert(db)
    if not ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    return {"ok": True, "message": "Test alert sent"}
