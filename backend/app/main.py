import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import BASE_DIR, settings
from app.database import async_session_factory, init_db
from app.routers import auth, energy, hardware, metrics, proxmox, services, settings as settings_router, setup
from app.security import SESSION_COOKIE_NAME, verify_session_token
from app.services.scheduler import background_scheduler_loop

FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    task = asyncio.create_task(background_scheduler_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="GarduX",
    description="Universal Real-Time Server Monitoring, Power Cost & Cloudflare Service Cockpit",
    version="1.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/"):
        public_prefixes = ("/api/auth/", "/api/setup/", "/api/health")
        if not any(path.startswith(p) for p in public_prefixes):
            async with async_session_factory() as db:
                res = await db.execute(text("SELECT session_ttl_hours FROM auth_config WHERE id = 1"))
                row = res.fetchone()
                if not row:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={"detail": "Setup required"},
                    )
                ttl_hours = int(row[0])
                token = request.cookies.get(SESSION_COOKIE_NAME, "")
                if not verify_session_token(token, max_age_hours=ttl_hours):
                    return JSONResponse(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        content={"detail": "Authentication required"},
                    )
    return await call_next(request)


app.include_router(auth.router)
app.include_router(setup.router)
app.include_router(hardware.router)
app.include_router(energy.router)
app.include_router(proxmox.router)
app.include_router(services.router)
app.include_router(metrics.router)
app.include_router(settings_router.router)

if (FRONTEND_DIR / "static").exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR / "static")), name="static")


@app.get("/", include_in_schema=False)
async def serve_index():
    async with async_session_factory() as db:
        res = await db.execute(text("SELECT id FROM auth_config WHERE id = 1"))
        if not res.fetchone():
            return RedirectResponse(url="/setup")
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/setup", include_in_schema=False)
async def serve_setup():
    return FileResponse(str(FRONTEND_DIR / "setup.html"))


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "demo_mode": settings.GARDUX_DEMO_MODE}
