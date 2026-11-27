from pathlib import Path
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    is_encrypted BOOLEAN DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS auth_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    pattern_hash TEXT NOT NULL,
    session_ttl_hours INTEGER DEFAULT 24,
    behind_cloudflare BOOLEAN DEFAULT 1,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS auth_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ip_address TEXT NOT NULL,
    success BOOLEAN NOT NULL,
    user_agent TEXT,
    attempted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS metrics_minute (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    cpu_percent REAL,
    ram_percent REAL,
    io_delay REAL,
    cpu_temp_c REAL,
    power_watt REAL,
    energy_kwh REAL,
    cost_amount REAL,
    rx_mbps REAL,
    tx_mbps REAL
);

CREATE TABLE IF NOT EXISTS energy_daily (
    date_str TEXT PRIMARY KEY,
    avg_watt REAL,
    peak_watt REAL,
    total_kwh REAL,
    total_cost REAL,
    currency TEXT DEFAULT 'IDR'
);

CREATE TABLE IF NOT EXISTS web_services (
    hostname TEXT PRIMARY KEY,
    target_service TEXT NOT NULL,
    source_type TEXT,
    source_id TEXT,
    last_status_code INTEGER,
    is_online BOOLEAN DEFAULT 0,
    latency_ms REAL,
    last_cpu_percent REAL,
    last_ram_mb REAL,
    last_ram_limit_mb REAL,
    last_checked_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS alert_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    severity TEXT NOT NULL,
    category TEXT NOT NULL,
    message TEXT NOT NULL,
    notified_telegram BOOLEAN DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db_url(db_path: str | None = None) -> str:
    path = Path(db_path or settings.GARDUX_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{path.as_posix()}"


engine: AsyncEngine = create_async_engine(
    get_db_url(),
    echo=False,
    connect_args={"timeout": 30},
)
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db(target_engine: AsyncEngine | None = None) -> None:
    eng = target_engine or engine
    async with eng.begin() as conn:
        await conn.execute(text("PRAGMA journal_mode=WAL;"))
        await conn.execute(text("PRAGMA synchronous=NORMAL;"))
        await conn.execute(text("PRAGMA foreign_keys=ON;"))
        for stmt in SCHEMA_SQL.strip().split(";"):
            cleaned = stmt.strip()
            if cleaned:
                await conn.execute(text(cleaned))


async def get_db():
    async with async_session_factory() as session:
        yield session
