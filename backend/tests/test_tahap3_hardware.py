import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.collectors.host_hardware import get_thermal_metrics
from app.config import settings
from app.database import async_session_factory, init_db
from app.main import app
from app.security import hash_pattern


def test_it8620_sensor_filtering(monkeypatch):
    sample_sensors = {
        "coretemp-isa-0000": {
            "Package id 0": {"temp1_input": 48.0},
            "Core 0": {"temp2_input": 45.0},
        },
        "it8620-isa-0290": {
            "temp1": {"temp1_input": 37.0},
            "temp3": {"temp3_input": -128.0},
            "fan1": {"fan1_input": 1420.0},
            "fan2": {"fan2_input": 0.0},
            "in0": {"in0_input": 1.05},
            "3VSB": {"in7_input": 3.31},
            "intrusion0": {"intrusion0_alarm": 1.0},
        },
    }
    monkeypatch.setattr("app.collectors.host_hardware._run_cmd_json", lambda cmd, timeout=3.0: sample_sensors)
    res = get_thermal_metrics()
    assert res["cpu_package_c"] == 48.0
    assert res["motherboard_c"] == 37.0
    assert all(t["temp_c"] > 0 for t in res["other_temps"])
    assert len(res["fans_rpm"]) == 1
    assert res["fans_rpm"][0]["rpm"] == 1420
    assert len(res["voltages"]) == 2


@pytest.mark.asyncio
async def test_tahap3_hardware_real_and_demo():
    await init_db()
    async with async_session_factory() as db:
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
        auth_resp = await client.post("/api/auth/verify", json={"pattern": [1, 4, 7, 8, 9]})
        assert auth_resp.status_code == 200

        # Real mode (graceful fallback on any OS)
        settings.GARDUX_DEMO_MODE = False
        snap = await client.get("/api/hardware/snapshot")
        assert snap.status_code == 200
        body = snap.json()
        assert "cpu_percent" in body
        assert "thermal" in body

        disks = await client.get("/api/hardware/disks")
        assert disks.status_code == 200
        assert isinstance(disks.json()["disks"], list)

        # Demo mode
        settings.GARDUX_DEMO_MODE = True
        demo_snap = await client.get("/api/hardware/snapshot")
        assert demo_snap.status_code == 200
        assert demo_snap.json()["hostname"] == "pve-gardux-demo"

        demo_disks = await client.get("/api/hardware/disks")
        assert demo_disks.status_code == 200
        assert len(demo_disks.json()["disks"]) >= 2

        settings.GARDUX_DEMO_MODE = False

        async with async_session_factory() as db:
            await db.execute(text("DELETE FROM auth_attempts"))
            await db.execute(text("DELETE FROM auth_config"))
            await db.commit()
