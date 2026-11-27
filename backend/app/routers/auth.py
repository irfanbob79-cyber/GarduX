from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.security import (
    MAX_FAILED_ATTEMPTS,
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    get_client_ip,
    hash_pattern,
    is_ip_blocked,
    record_auth_attempt,
    require_authenticated_session,
    set_session_cookie,
    verify_pattern,
    verify_session_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class PatternVerifyRequest(BaseModel):
    pattern: list[int] = Field(..., min_length=5, max_length=9)


class PatternChangeRequest(BaseModel):
    old_pattern: list[int] = Field(..., min_length=5, max_length=9)
    new_pattern: list[int] = Field(..., min_length=5, max_length=9)


@router.get("/status")
async def auth_status(request: Request, db: AsyncSession = Depends(get_db)):
    res = await db.execute(text("SELECT session_ttl_hours FROM auth_config WHERE id = 1"))
    row = res.fetchone()
    if not row:
        return {"setup_completed": False, "authenticated": False}

    ttl_hours = int(row[0])
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    authenticated = verify_session_token(token, max_age_hours=ttl_hours) is not None
    return {"setup_completed": True, "authenticated": authenticated}


@router.post("/verify")
async def verify_pattern_endpoint(
    payload: PatternVerifyRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        text("SELECT pattern_hash, session_ttl_hours, behind_cloudflare FROM auth_config WHERE id = 1")
    )
    row = res.fetchone()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Setup has not been completed",
        )

    pattern_hash, ttl_hours, behind_cloudflare = row[0], int(row[1]), bool(row[2])
    client_ip = get_client_ip(request, behind_cloudflare=behind_cloudflare)
    user_agent = request.headers.get("user-agent", "")

    blocked, retry_after = await is_ip_blocked(db, client_ip)
    if blocked:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    if verify_pattern(payload.pattern, pattern_hash):
        await record_auth_attempt(db, client_ip, True, user_agent)
        set_session_cookie(response, request, client_ip, ttl_hours=ttl_hours)
        return {"ok": True, "authenticated": True}

    failures = await record_auth_attempt(db, client_ip, False, user_agent)
    if failures >= MAX_FAILED_ATTEMPTS:
        from app.services.telegram_bot import send_alert_with_cooldown
        await send_alert_with_cooldown(
            db,
            "security",
            "critical",
            f"Brute-force detected: 5 failed pattern attempts from IP {client_ip}. Blocked for 15m.",
            bypass_cooldown=True,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. IP blocked for 15 minutes.",
            headers={"Retry-After": "900"},
        )

    remaining = MAX_FAILED_ATTEMPTS - failures
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=f"Invalid pattern. {remaining} attempts remaining.",
    )


@router.post("/logout")
async def logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True, "authenticated": False}


@router.put("/change-pattern")
async def change_pattern(
    payload: PatternChangeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    await require_authenticated_session(request, db)
    res = await db.execute(text("SELECT pattern_hash FROM auth_config WHERE id = 1"))
    row = res.fetchone()
    if not row or not verify_pattern(payload.old_pattern, row[0]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current pattern is incorrect",
        )

    try:
        new_hash = hash_pattern(payload.new_pattern)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    await db.execute(
        text("UPDATE auth_config SET pattern_hash = :hash, updated_at = CURRENT_TIMESTAMP WHERE id = 1"),
        {"hash": new_hash},
    )
    await db.commit()
    return {"ok": True}
