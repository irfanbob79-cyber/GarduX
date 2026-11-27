import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings
from app.database import async_session_factory, init_db
from app.main import app
from app.security import encrypt_value, hash_pattern


@pytest.mark.asyncio
async def test_tahap7_websocket_and_settings_masking():
    await init_db()
    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(text("DELETE FROM settings"))
        await db.execute(
            text(
                "INSERT INTO auth_config (id, pattern_hash, session_ttl_hours, behind_cloudflare) "
                "VALUES (1, :h, 24, 1)"
            ),
            {"h": hash_pattern([1, 4, 7, 8, 9])},
        )
        await db.execute(
            text("INSERT INTO settings (key, value, is_encrypted) VALUES ('cf_api_token', :v, 1)"),
            {"v": encrypt_value("real-secret-cf-token")},
        )
        await db.commit()

    settings.GARDUX_DEMO_MODE = True
    with TestClient(app) as client:
        # Verify pattern login
        r = client.post("/api/auth/verify", json={"pattern": [1, 4, 7, 8, 9]})
        assert r.status_code == 200

        # Settings endpoint masks encrypted secrets
        st = client.get("/api/settings")
        assert st.status_code == 200
        assert st.json()["settings"]["cf_api_token"] == "********"

        # WebSocket /ws/metrics streams live metrics JSON
        with client.websocket_connect("/ws/metrics") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "metrics"
            assert "host" in msg
            assert "power" in msg
            assert "webs" in msg

    settings.GARDUX_DEMO_MODE = False
    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_attempts"))
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(text("DELETE FROM settings"))
        await db.commit()
