import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.collectors.resource_mapper import map_service_resource
from app.database import async_session_factory, init_db
from app.main import app
from app.security import hash_pattern


@pytest.mark.asyncio
async def test_tahap6_cloudflare_local_yaml_and_resource_mapper(tmp_path):
    await init_db()

    # Test hierarchical resource mapper against Proxmox guest list
    guests = [{"vmid": 102, "name": "gardux", "type": "lxc", "ip": "192.168.123.12", "cpu": 2.5, "mem_mb": 78.0, "maxmem_mb": 512.0}]
    mapped = await map_service_resource("http://192.168.123.12:8440", proxmox_guests=guests)
    assert mapped["source_type"] == "proxmox_lxc"
    assert mapped["source_id"] == "102"
    assert "LXC 102" in mapped["location"]

    # Create temporary cloudflared config.yml
    cfg_file = tmp_path / "config.yml"
    cfg_file.write_text(
        "tunnel: test-tunnel\n"
        "ingress:\n"
        "  - hostname: gardux.local.test\n"
        "    service: http://127.0.0.1:8440\n"
        "  - service: http_status:404\n",
        encoding="utf-8",
    )

    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(text("DELETE FROM web_services"))
        await db.execute(
            text(
                "INSERT INTO auth_config (id, pattern_hash, session_ttl_hours, behind_cloudflare) "
                "VALUES (1, :h, 24, 1)"
            ),
            {"h": hash_pattern([1, 4, 7, 8, 9])},
        )
        await db.execute(
            text("INSERT OR REPLACE INTO settings (key, value, is_encrypted) VALUES ('cf_config_path', :p, 0)"),
            {"p": str(cfg_file)},
        )
        await db.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post("/api/auth/verify", json={"pattern": [1, 4, 7, 8, 9]})

        sync_resp = await client.post("/api/services/webs/sync")
        assert sync_resp.status_code == 200
        data = sync_resp.json()
        assert data["count"] == 1
        web = data["webs"][0]
        assert web["hostname"] == "gardux.local.test"
        assert web["is_this_panel"] is True

        list_resp = await client.get("/api/services/webs")
        assert list_resp.status_code == 200
        assert len(list_resp.json()["webs"]) == 1

    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_attempts"))
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(text("DELETE FROM web_services"))
        await db.execute(text("DELETE FROM settings"))
        await db.commit()
