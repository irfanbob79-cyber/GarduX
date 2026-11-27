import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings
from app.database import async_session_factory, init_db
from app.main import app
from app.security import hash_pattern


@pytest.mark.asyncio
async def test_tahap5_proxmox_guests_and_auth_protection():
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
            text("INSERT INTO settings (key, value, is_encrypted) VALUES ('server_mode', 'generic', 0)")
        )
        await db.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Unauthenticated action must be rejected with 401
        unauth = await client.post("/api/proxmox/guest/lxc/102/reboot")
        assert unauth.status_code == 401

        # Login
        await client.post("/api/auth/verify", json={"pattern": [1, 4, 7, 8, 9]})

        # Generic mode -> enabled: False
        settings.GARDUX_DEMO_MODE = False
        g_resp = await client.get("/api/proxmox/guests")
        assert g_resp.status_code == 200
        assert g_resp.json()["enabled"] is False

        # Demo mode -> returns simulated LXC & QEMU guests and allows action
        settings.GARDUX_DEMO_MODE = True
        demo_g = await client.get("/api/proxmox/guests")
        assert demo_g.status_code == 200
        assert demo_g.json()["enabled"] is True
        assert len(demo_g.json()["guests"]) >= 3

        act = await client.post("/api/proxmox/guest/lxc/102/reboot")
        assert act.status_code == 200
        assert act.json()["ok"] is True

        settings.GARDUX_DEMO_MODE = False

    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_attempts"))
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(text("DELETE FROM settings"))
        await db.commit()
