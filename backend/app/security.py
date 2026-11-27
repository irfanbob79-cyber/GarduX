import base64
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Iterable

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request, Response, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings

SESSION_COOKIE_NAME = "gardux_session"
MAX_FAILED_ATTEMPTS = 5
BLOCK_DURATION_MINUTES = 15

_ph = PasswordHasher(type=Type.ID)


def _derive_fernet_key(secret: str) -> bytes:
    try:
        raw = secret.encode("utf-8")
        Fernet(raw)
        return raw
    except Exception:
        digest = hashlib.sha256(secret.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest)


def get_fernet() -> Fernet:
    return Fernet(_derive_fernet_key(settings.get_app_secret()))


def encrypt_value(plaintext: str) -> str:
    if not plaintext:
        return ""
    return get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_value(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return ""


def normalize_pattern(pattern: Iterable[int]) -> str:
    nodes = list(pattern)
    if len(nodes) < 5 or len(nodes) > 9:
        raise ValueError("Pattern must contain between 5 and 9 nodes.")
    if len(set(nodes)) != len(nodes):
        raise ValueError("Pattern cannot contain duplicate nodes.")
    if any(not isinstance(n, int) or n < 1 or n > 9 for n in nodes):
        raise ValueError("Pattern nodes must be integers from 1 to 9.")
    return "-".join(str(n) for n in nodes)


def hash_pattern(pattern: Iterable[int]) -> str:
    serialized = normalize_pattern(pattern)
    return _ph.hash(serialized)


def verify_pattern(pattern: Iterable[int], pattern_hash: str) -> bool:
    try:
        serialized = normalize_pattern(pattern)
        return _ph.verify(pattern_hash, serialized)
    except (ValueError, VerifyMismatchError):
        return False


def _get_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.get_app_secret(), salt="gardux-session-v1")


def create_session_token(ip_address: str) -> str:
    serializer = _get_serializer()
    return serializer.dumps({"ip": ip_address, "auth": True})


def verify_session_token(token: str, max_age_hours: int = 24) -> dict | None:
    if not token:
        return None
    serializer = _get_serializer()
    try:
        data = serializer.loads(token, max_age=max_age_hours * 3600)
        if data.get("auth") is True:
            return data
        return None
    except (BadSignature, SignatureExpired):
        return None


def is_https_request(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", "").lower()
    return request.url.scheme == "https" or proto == "https"


def set_session_cookie(response: Response, request: Request, ip_address: str, ttl_hours: int = 24) -> None:
    token = create_session_token(ip_address)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=ttl_hours * 3600,
        httponly=True,
        samesite="strict",
        secure=is_https_request(request),
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def get_client_ip(request: Request, behind_cloudflare: bool = True) -> str:
    if behind_cloudflare:
        cf_ip = request.headers.get("cf-connecting-ip")
        if cf_ip:
            return cf_ip.strip()
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


async def is_ip_blocked(db: AsyncSession, ip_address: str) -> tuple[bool, int]:
    """Return (blocked, retry_after_seconds) if ip has >= 5 consecutive failures in last 15m."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=BLOCK_DURATION_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
    res = await db.execute(
        text(
            "SELECT success, attempted_at FROM auth_attempts "
            "WHERE ip_address = :ip AND attempted_at >= :cutoff "
            "ORDER BY id DESC LIMIT :limit"
        ),
        {"ip": ip_address, "cutoff": cutoff, "limit": MAX_FAILED_ATTEMPTS},
    )
    rows = res.fetchall()
    if len(rows) < MAX_FAILED_ATTEMPTS:
        return False, 0

    consecutive_failures = 0
    latest_attempt_str = rows[0][1]
    for row in rows:
        if bool(row[0]) is False:
            consecutive_failures += 1
        else:
            break

    if consecutive_failures >= MAX_FAILED_ATTEMPTS:
        try:
            latest_dt = datetime.strptime(latest_attempt_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            unlock_at = latest_dt + timedelta(minutes=BLOCK_DURATION_MINUTES)
            remaining = int((unlock_at - datetime.now(timezone.utc)).total_seconds())
            if remaining > 0:
                return True, remaining
        except Exception:
            return True, BLOCK_DURATION_MINUTES * 60
    return False, 0


async def record_auth_attempt(db: AsyncSession, ip_address: str, success: bool, user_agent: str = "") -> int:
    """Record attempt and return current consecutive failure count in window."""
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    await db.execute(
        text(
            "INSERT INTO auth_attempts (ip_address, success, user_agent, attempted_at) "
            "VALUES (:ip, :success, :ua, :ts)"
        ),
        {"ip": ip_address, "success": 1 if success else 0, "ua": user_agent[:255], "ts": now_str},
    )
    await db.commit()

    if success:
        return 0

    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=BLOCK_DURATION_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
    res = await db.execute(
        text(
            "SELECT success FROM auth_attempts "
            "WHERE ip_address = :ip AND attempted_at >= :cutoff "
            "ORDER BY id DESC LIMIT :limit"
        ),
        {"ip": ip_address, "cutoff": cutoff, "limit": MAX_FAILED_ATTEMPTS},
    )
    failures = 0
    for row in res.fetchall():
        if bool(row[0]) is False:
            failures += 1
        else:
            break
    return failures


async def require_authenticated_session(request: Request, db: AsyncSession) -> dict:
    res = await db.execute(text("SELECT session_ttl_hours FROM auth_config WHERE id = 1"))
    row = res.fetchone()
    ttl_hours = int(row[0]) if row else 24

    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    session_data = verify_session_token(token, max_age_hours=ttl_hours)
    if not session_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return session_data
