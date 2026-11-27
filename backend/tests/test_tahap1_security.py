import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import async_session_factory, init_db
from app.main import app
from app.security import decrypt_value, encrypt_value, hash_pattern


@pytest.mark.asyncio
async def test_tahap1_db_crypto_auth_and_rate_limit():
    await init_db()

    # Verify Fernet encryption round-trip
    secret_token = "pve-secret-token-123"
    encrypted = encrypt_value(secret_token)
    assert encrypted != secret_token
    assert decrypt_value(encrypted) == secret_token

    # Seed an initial pattern [1, 4, 7, 8, 9]
    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_attempts"))
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(
            text(
                "INSERT INTO auth_config (id, pattern_hash, session_ttl_hours, behind_cloudflare) "
                "VALUES (1, :h, 24, 1)"
            ),
            {"h": hash_pattern([1, 4, 7, 8, 9])},
        )
        await db.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Health check should be public
        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Correct pattern -> 200 + gardux_session cookie
        ok_resp = await client.post(
            "/api/auth/verify",
            json={"pattern": [1, 4, 7, 8, 9]},
            headers={"CF-Connecting-IP": "203.0.113.10"},
        )
        assert ok_resp.status_code == 200
        assert "gardux_session" in ok_resp.cookies

        # Change pattern works when authenticated
        chg_resp = await client.put(
            "/api/auth/change-pattern",
            json={"old_pattern": [1, 4, 7, 8, 9], "new_pattern": [1, 2, 3, 6, 9]},
        )
        assert chg_resp.status_code == 200

        # 5 consecutive wrong attempts from a different CF IP -> 429 on 5th attempt
        attacker_headers = {"CF-Connecting-IP": "198.51.100.77"}
        for i in range(4):
            bad = await client.post(
                "/api/auth/verify",
                json={"pattern": [9, 8, 7, 4, 1]},
                headers=attacker_headers,
            )
            assert bad.status_code == 401, f"Expected 401 on attempt {i + 1}"

        fifth = await client.post(
            "/api/auth/verify",
            json={"pattern": [9, 8, 7, 4, 1]},
            headers=attacker_headers,
        )
        assert fifth.status_code == 429

        # Even valid pattern from blocked IP should still return 429
        blocked_valid = await client.post(
            "/api/auth/verify",
            json={"pattern": [1, 2, 3, 6, 9]},
            headers=attacker_headers,
        )
        assert blocked_valid.status_code == 429

        # Clean up test state
        async with async_session_factory() as db:
            await db.execute(text("DELETE FROM auth_attempts"))
            await db.execute(text("DELETE FROM auth_config"))
            await db.commit()
