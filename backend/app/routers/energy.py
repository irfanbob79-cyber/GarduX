import csv
import io
from datetime import datetime, timedelta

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
    now = datetime.now()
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
async def energy_summary(
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    cfg = await load_settings_map(db)
    currency = cfg.get("currency", "IDR")
    symbol = cfg.get("currency_symbol", "Rp")
    tariff = float(cfg.get("tariff_per_kwh", "1444.70"))
    power_source = cfg.get("power_source", "estimator")

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    yesterday_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    week_start_str = (now - timedelta(days=6)).strftime("%Y-%m-%d")
    month_prefix = now.strftime("%Y-%m")

    today_res = await db.execute(
        text("SELECT total_kwh, total_cost, avg_watt, peak_watt FROM energy_daily WHERE date_str = :d"),
        {"d": today_str},
    )
    today_row = today_res.fetchone()
    today_kwh = float(today_row[0]) if today_row else 0.0
    today_cost = float(today_row[1]) if today_row else 0.0
    avg_watt = float(today_row[2]) if today_row else float(cfg.get("idle_watt", "25.0"))

    yest_res = await db.execute(
        text("SELECT total_kwh, total_cost FROM energy_daily WHERE date_str = :d"),
        {"d": yesterday_str},
    )
    yest_row = yest_res.fetchone()
    yesterday_kwh = float(yest_row[0]) if yest_row else 0.0
    yesterday_cost = float(yest_row[1]) if yest_row else 0.0

    week_res = await db.execute(
        text("SELECT COALESCE(SUM(total_kwh), 0), COALESCE(SUM(total_cost), 0) FROM energy_daily WHERE date_str >= :ws AND date_str <= :td"),
        {"ws": week_start_str, "td": today_str},
    )
    week_row = week_res.fetchone()
    week_kwh = float(week_row[0]) if week_row else 0.0
    week_cost = float(week_row[1]) if week_row else 0.0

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

    # Daily history (filtered by start_date/end_date if provided, else last 30 days)
    if start_date and end_date:
        daily_res = await db.execute(
            text(
                "SELECT date_str, avg_watt, peak_watt, total_kwh, total_cost, currency "
                "FROM energy_daily WHERE date_str >= :sd AND date_str <= :ed ORDER BY date_str ASC"
            ),
            {"sd": start_date, "ed": end_date},
        )
        daily_rows = daily_res.fetchall()
    elif start_date:
        daily_res = await db.execute(
            text(
                "SELECT date_str, avg_watt, peak_watt, total_kwh, total_cost, currency "
                "FROM energy_daily WHERE date_str >= :sd ORDER BY date_str ASC"
            ),
            {"sd": start_date},
        )
        daily_rows = daily_res.fetchall()
    elif end_date:
        daily_res = await db.execute(
            text(
                "SELECT date_str, avg_watt, peak_watt, total_kwh, total_cost, currency "
                "FROM energy_daily WHERE date_str <= :ed ORDER BY date_str ASC"
            ),
            {"ed": end_date},
        )
        daily_rows = daily_res.fetchall()
    else:
        daily_res = await db.execute(
            text(
                "SELECT date_str, avg_watt, peak_watt, total_kwh, total_cost, currency "
                "FROM energy_daily ORDER BY date_str DESC LIMIT 30"
            )
        )
        daily_rows = list(reversed(daily_res.fetchall()))

    daily_history = [
        {
            "date": r[0],
            "avg_watt": round(float(r[1]), 1),
            "peak_watt": round(float(r[2]), 1),
            "total_kwh": round(float(r[3]), 4),
            "total_cost": round(float(r[4]), 2),
            "currency": r[5],
        }
        for r in daily_rows
    ]

    # Weekly aggregation (last 12 weeks or within date filter)
    weekly_res = await db.execute(
        text(
            "SELECT strftime('%Y-W%W', date_str) as wk, AVG(avg_watt), MAX(peak_watt), "
            "SUM(total_kwh), SUM(total_cost), MAX(currency), MIN(date_str), MAX(date_str) "
            "FROM energy_daily "
            + ("WHERE date_str >= :sd " if start_date else "")
            + ("AND date_str <= :ed " if (start_date and end_date) else ("WHERE date_str <= :ed " if end_date else ""))
            + "GROUP BY wk ORDER BY wk DESC LIMIT 12"
        ),
        {k: v for k, v in (("sd", start_date), ("ed", end_date)) if v},
    )
    weekly_history = [
        {
            "period": f"{r[0]} ({r[6][5:]}..{r[7][5:]})",
            "avg_watt": round(float(r[1] or 0), 1),
            "peak_watt": round(float(r[2] or 0), 1),
            "total_kwh": round(float(r[3] or 0), 4),
            "total_cost": round(float(r[4] or 0), 2),
            "currency": r[5] or currency,
        }
        for r in reversed(weekly_res.fetchall())
    ]

    # Monthly aggregation (last 12 months or within date filter)
    monthly_res = await db.execute(
        text(
            "SELECT strftime('%Y-%m', date_str) as mo, AVG(avg_watt), MAX(peak_watt), "
            "SUM(total_kwh), SUM(total_cost), MAX(currency) "
            "FROM energy_daily "
            + ("WHERE date_str >= :sd " if start_date else "")
            + ("AND date_str <= :ed " if (start_date and end_date) else ("WHERE date_str <= :ed " if end_date else ""))
            + "GROUP BY mo ORDER BY mo DESC LIMIT 12"
        ),
        {k: v for k, v in (("sd", start_date), ("ed", end_date)) if v},
    )
    monthly_history = [
        {
            "period": r[0],
            "avg_watt": round(float(r[1] or 0), 1),
            "peak_watt": round(float(r[2] or 0), 1),
            "total_kwh": round(float(r[3] or 0), 4),
            "total_cost": round(float(r[4] or 0), 2),
            "currency": r[5] or currency,
        }
        for r in reversed(monthly_res.fetchall())
    ]

    filtered_total_kwh = round(sum(d["total_kwh"] for d in daily_history), 4)
    filtered_total_cost = round(sum(d["total_cost"] for d in daily_history), 2)

    return {
        "currency": currency,
        "currency_symbol": symbol,
        "tariff_per_kwh": tariff,
        "power_source": power_source,
        "today_kwh": round(today_kwh, 4),
        "today_cost": round(today_cost, 2),
        "yesterday_kwh": round(yesterday_kwh, 4),
        "yesterday_cost": round(yesterday_cost, 2),
        "week_kwh": round(week_kwh, 4),
        "week_cost": round(week_cost, 2),
        "month_kwh": round(month_kwh, 4),
        "month_cost": round(month_cost, 2),
        "projected_30d_kwh": round(proj_30d_kwh, 2),
        "projected_30d_cost": round(proj_30d_cost, 2),
        "filtered_total_kwh": filtered_total_kwh,
        "filtered_total_cost": filtered_total_cost,
        "daily_history": daily_history,
        "weekly_history": weekly_history,
        "monthly_history": monthly_history,
    }


@router.get("/api/energy/export.csv")
async def export_energy_csv(
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    where_clauses = []
    params = {}
    if start_date:
        where_clauses.append("date_str >= :sd")
        params["sd"] = start_date
    if end_date:
        where_clauses.append("date_str <= :ed")
        params["ed"] = end_date
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    res = await db.execute(
        text(f"SELECT date_str, avg_watt, peak_watt, total_kwh, total_cost, currency FROM energy_daily {where_sql} ORDER BY date_str DESC"),
        params,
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
