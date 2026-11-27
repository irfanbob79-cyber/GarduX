import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import async_session_factory, init_db
from app.main import app
from app.security import decrypt_value


@pytest.mark.asyncio
async def test_tahap2_setup_wizard_and_frontend_routes():
    await init_db()
    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_attempts"))
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(text("DELETE FROM settings"))
        await db.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Before setup, / redirects to /setup
        root_resp = await client.get("/", follow_redirects=False)
        assert root_resp.status_code == 307
        assert root_resp.headers["location"] == "/setup"

        # /setup returns HTML
        setup_page = await client.get("/setup")
        assert setup_page.status_code == 200
        assert "setupWizard" in setup_page.text

        # Status shows not completed
        st = await client.get("/api/setup/status")
        assert st.status_code == 200
        assert st.json()["setup_completed"] is False

        # Complete setup
        payload = {
            "language": "id",
            "pattern": [1, 4, 7, 8, 9],
            "server_mode": "proxmox",
            "proxmox_url": "https://192.168.1.10:8006",
            "proxmox_node": "pve",
            "proxmox_token_id": "root@pam!gardux",
            "proxmox_token_secret": "super-secret-pve-token",
            "cf_api_token": "cf-secret-token",
            "telegram_bot_token": "tg-secret-token",
        }
        comp = await client.post("/api/setup/complete", json=payload)
        assert comp.status_code == 200
        assert "gardux_session" in comp.cookies

        # Re-running setup is blocked (403)
        comp2 = await client.post("/api/setup/complete", json=payload)
        assert comp2.status_code == 403

        # Verify secrets are encrypted in SQLite
        async with async_session_factory() as db:
            res = await db.execute(
                text("SELECT value, is_encrypted FROM settings WHERE key = 'proxmox_token_secret'")
            )
            row = res.fetchone()
            assert row is not None
            assert row[1] == 1
            assert row[0] != "super-secret-pve-token"
            assert decrypt_value(row[0]) == "super-secret-pve-token"

        # After setup, / serves index.html with Pattern Lock overlay
        idx = await client.get("/")
        assert idx.status_code == 200
        assert "lockSvg" in idx.text

        # Clean up
        async with async_session_factory() as db:
            await db.execute(text("DELETE FROM auth_attempts"))
            await db.execute(text("DELETE FROM auth_config"))
            await db.execute(text("DELETE FROM settings"))
            await db.commit()
