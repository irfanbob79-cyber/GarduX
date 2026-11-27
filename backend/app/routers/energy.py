import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.power_meter import calculate_minute_energy_and_cost
from app.database import get_db

router = APIRouter(tags=["energy"])


async def load_settings_map(db: AsyncSession) -> dict[str, str]:
    res = await db.execute(text("SELECT key, value FROM settings WHERE is_encrypted = 0"))
    return {row[0]: row[1] for row in res.fetchall()}


async def record_minute_sample(
    db: AsyncSession,
    cpu_percent: float,
    ram_percent: float,
    io_delay: float,
    cpu_temp_c: float | None,
    power_watt: float,
    rx_mbps: float,
    tx_mbps: float,
    tariff_per_kwh: float,
    currency: str = "IDR",
) -> tuple[float, float]:
    kwh_1m, cost_1m = calculate_minute_energy_and_cost(power_watt, tariff_per_kwh)
    now = datetime.now(timezone.utc)
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    date_str = now.strftime("%Y-%m-%d")

    await db.execute(
        text(
            "INSERT INTO metrics_minute "
            "(recorded_at, cpu_percent, ram_percent, io_delay, cpu_temp_c, power_watt, energy_kwh, cost_amount, rx_mbps, tx_mbps) "
            "VALUES (:ts, :cpu, :ram, :io, :temp, :watt, :kwh, :cost, :rx, :tx)"
        ),
        {
            "ts": now_str,
            "cpu": cpu_percent,
            "ram": ram_percent,
            "io": io_delay,
            "temp": cpu_temp_c,
            "watt": power_watt,
            "kwh": kwh_1m,
            "cost": cost_1m,
            "rx": rx_mbps,
            "tx": tx_mbps,
        },
    )

    await db.execute(
        text(
            "INSERT INTO energy_daily (date_str, avg_watt, peak_watt, total_kwh, total_cost, currency) "
            "VALUES (:d, :w, :w, :kwh, :cost, :cur) "
            "ON CONFLICT(date_str) DO UPDATE SET "
            "avg_watt = (avg_watt + :w) / 2.0, "
            "peak_watt = MAX(peak_watt, :w), "
            "total_kwh = total_kwh + :kwh, "
            "total_cost = total_cost + :cost, "
            "currency = :cur"
        ),
        {"d": date_str, "w": power_watt, "kwh": kwh_1m, "cost": cost_1m, "cur": currency},
    )
    await db.commit()
    return kwh_1m, cost_1m


@router.get("/api/energy/summary")
async def energy_summary(db: AsyncSession = Depends(get_db)):
    cfg = await load_settings_map(db)
    currency = cfg.get("currency", "IDR")
    symbol = cfg.get("currency_symbol", "Rp")
    tariff = float(cfg.get("tariff_per_kwh", "1444.70"))
    power_source = cfg.get("power_source", "estimator")

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month_prefix = datetime.now(timezone.utc).strftime("%Y-%m")

    today_res = await db.execute(
        text("SELECT total_kwh, total_cost, avg_watt, peak_watt FROM energy_daily WHERE date_str = :d"),
        {"d": today_str},
    )
    today_row = today_res.fetchone()
    today_kwh = float(today_row[0]) if today_row else 0.0
    today_cost = float(today_row[1]) if today_row else 0.0
    avg_watt = float(today_row[2]) if today_row else float(cfg.get("idle_watt", "25.0"))

    month_res = await db.execute(
        text("SELECT COALESCE(SUM(total_kwh), 0), COALESCE(SUM(total_cost), 0) FROM energy_daily WHERE date_str LIKE :m"),
        {"m": f"{month_prefix}%"},
    )
    month_row = month_res.fetchone()
    month_kwh = float(month_row[0]) if month_row else 0.0
    month_cost = float(month_row[1]) if month_row else 0.0

    # 30-day projection based on average watt
    proj_30d_kwh = (avg_watt * 24.0 * 30.0) / 1000.0
    proj_30d_cost = proj_30d_kwh * tariff

    daily_res = await db.execute(
        text(
            "SELECT date_str, avg_watt, peak_watt, total_kwh, total_cost, currency "
            "FROM energy_daily ORDER BY date_str DESC LIMIT 30"
        )
    )
    daily_history = [
        {
            "date": r[0],
            "avg_watt": round(float(r[1]), 1),
            "peak_watt": round(float(r[2]), 1),
            "total_kwh": round(float(r[3]), 4),
            "total_cost": round(float(r[4]), 2),
            "currency": r[5],
        }
        for r in reversed(daily_res.fetchall())
    ]

    return {
        "currency": currency,
        "currency_symbol": symbol,
        "tariff_per_kwh": tariff,
        "power_source": power_source,
        "today_kwh": round(today_kwh, 4),
        "today_cost": round(today_cost, 2),
        "month_kwh": round(month_kwh, 4),
        "month_cost": round(month_cost, 2),
        "projected_30d_kwh": round(proj_30d_kwh, 2),
        "projected_30d_cost": round(proj_30d_cost, 2),
        "daily_history": daily_history,
    }


@router.get("/api/energy/export.csv")
async def export_energy_csv(db: AsyncSession = Depends(get_db)):
    res = await db.execute(
        text("SELECT date_str, avg_watt, peak_watt, total_kwh, total_cost, currency FROM energy_daily ORDER BY date_str DESC")
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Date", "Avg Watt", "Peak Watt", "Total kWh", "Total Cost", "Currency"])
    for r in res.fetchall():
        writer.writerow([r[0], round(r[1], 2), round(r[2], 2), round(r[3], 5), round(r[4], 2), r[5]])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=gardux-energy-report.csv"},
    )


@router.get("/api/history/metrics")
async def metrics_history(range: str = Query(default="24h"), db: AsyncSession = Depends(get_db)):
    limit = 1440 if range == "24h" else 360
    res = await db.execute(
        text(
            "SELECT recorded_at, cpu_percent, ram_percent, io_delay, cpu_temp_c, power_watt, rx_mbps, tx_mbps "
            "FROM metrics_minute ORDER BY id DESC LIMIT :lim"
        ),
        {"lim": limit},
    )
    rows = res.fetchall()
    return {
        "range": range,
        "points": [
            {
                "recorded_at": r[0],
                "cpu_percent": r[1],
                "ram_percent": r[2],
                "io_delay": r[3],
                "cpu_temp_c": r[4],
                "power_watt": r[5],
                "rx_mbps": r[6],
                "tx_mbps": r[7],
            }
            for r in reversed(rows)
        ],
    }
