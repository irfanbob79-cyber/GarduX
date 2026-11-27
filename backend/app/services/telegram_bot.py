import time
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.security import decrypt_value

COOLDOWN_SECONDS = 900  # 15 minutes per category
_last_sent: dict[str, float] = {}


async def _get_telegram_creds(db: AsyncSession) -> tuple[str, str]:
    res = await db.execute(
        text("SELECT key, value, is_encrypted FROM settings WHERE key IN ('telegram_bot_token', 'telegram_chat_id')")
    )
    token = ""
    chat_id = ""
    for k, v, is_enc in res.fetchall():
        val = decrypt_value(v) if is_enc else v
        if k == "telegram_bot_token":
            token = val
        elif k == "telegram_chat_id":
            chat_id = val
    return token, chat_id


async def send_telegram_message(token: str, chat_id: str, message: str) -> tuple[bool, str]:
    if not token or not chat_id:
        return False, "Telegram Bot Token or Chat ID is not configured"
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.post(url, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})
            if resp.status_code == 200:
                return True, "ok"
            return False, f"Telegram API {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:
        return False, str(exc)


async def send_alert_with_cooldown(
    db: AsyncSession,
    category: str,
    severity: str,
    message: str,
    bypass_cooldown: bool = False,
) -> bool:
    now = time.monotonic()
    if not bypass_cooldown:
        last = _last_sent.get(category, 0.0)
        if (now - last) < COOLDOWN_SECONDS:
            return False

    token, chat_id = await _get_telegram_creds(db)
    notified = False
    if token and chat_id:
        prefix = "🚨" if severity == "critical" else ("⚠️" if severity == "warning" else "ℹ️")
        ok, _ = await send_telegram_message(token, chat_id, f"{prefix} <b>GarduX [{category.upper()}]</b>\n{message}")
        if ok:
            notified = True
            _last_sent[category] = now

    await db.execute(
        text(
            "INSERT INTO alert_logs (severity, category, message, notified_telegram) "
            "VALUES (:sev, :cat, :msg, :nt)"
        ),
        {"sev": severity, "cat": category, "msg": message, "nt": 1 if notified else 0},
    )
    await db.commit()
    return notified


async def send_test_alert(db: AsyncSession) -> tuple[bool, str]:
    token, chat_id = await _get_telegram_creds(db)
    return await send_telegram_message(token, chat_id, "✅ <b>GarduX Test Alert</b>\nTelegram integration is active and working!")
