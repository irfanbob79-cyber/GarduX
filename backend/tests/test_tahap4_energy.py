import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.collectors.power_meter import calculate_minute_energy_and_cost, estimate_cpu_watt
from app.database import async_session_factory, init_db
from app.main import app
from app.routers.energy import record_minute_sample
from app.security import hash_pattern


@pytest.mark.asyncio
async def test_tahap4_energy_calculation_and_persistence():
    await init_db()
    # 60W for 1 minute = 0.001 kWh; at Rp 1444.70/kWh = Rp 1.4447
    kwh, cost = calculate_minute_energy_and_cost(60.0, 1444.70)
    assert abs(kwh - 0.001) < 1e-6
    assert abs(cost - 1.4447) < 1e-4

    # CPU estimator check
    assert estimate_cpu_watt(50.0, idle_watt=20.0, full_load_watt=100.0) == 60.0

    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(text("DELETE FROM metrics_minute"))
        await db.execute(text("DELETE FROM energy_daily"))
        await db.execute(
            text(
                "INSERT INTO auth_config (id, pattern_hash, session_ttl_hours, behind_cloudflare) "
                "VALUES (1, :h, 24, 1)"
            ),
            {"h": hash_pattern([1, 4, 7, 8, 9])},
        )
        await db.execute(
            text(
                "INSERT OR REPLACE INTO settings (key, value, is_encrypted) "
                "VALUES ('tariff_per_kwh', '1444.70', 0), ('currency', 'IDR', 0), ('currency_symbol', 'Rp', 0)"
            )
        )
        await db.commit()

        await record_minute_sample(
            db=db,
            cpu_percent=42.0,
            ram_percent=55.0,
            io_delay=1.1,
            cpu_temp_c=49.5,
            power_watt=60.0,
            rx_mbps=12.4,
            tx_mbps=4.2,
            tariff_per_kwh=1444.70,
            currency="IDR",
        )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post("/api/auth/verify", json={"pattern": [1, 4, 7, 8, 9]})

        summary = await client.get("/api/energy/summary")
        assert summary.status_code == 200
        s = summary.json()
        assert s["today_kwh"] >= 0.001
        assert s["today_cost"] >= 1.44
        assert "yesterday_kwh" in s
        assert "week_kwh" in s
        assert "weekly_history" in s
        assert "monthly_history" in s
        assert len(s["daily_history"]) >= 1

        # Date range filter returns empty when outside range
        filtered = await client.get("/api/energy/summary?start_date=2020-01-01&end_date=2020-01-02")
        assert filtered.status_code == 200
        assert filtered.json()["daily_history"] == []

        csv_resp = await client.get("/api/energy/export.csv")
        assert csv_resp.status_code == 200
        assert "Date,Avg Watt,Peak Watt,Total kWh,Total Cost,Currency" in csv_resp.text

        hist = await client.get("/api/history/metrics?range=24h")
        assert hist.status_code == 200
        assert len(hist.json()["points"]) >= 1

    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_attempts"))
        await db.execute(text("DELETE FROM auth_config"))
        await db.execute(text("DELETE FROM metrics_minute"))
        await db.execute(text("DELETE FROM energy_daily"))
        await db.execute(text("DELETE FROM settings"))
        await db.commit()
