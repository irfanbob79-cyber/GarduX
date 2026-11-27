from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.cloudflare_sync import sync_web_services
from app.collectors.mock_generator import generate_demo_webs
from app.collectors.resource_mapper import restart_docker_container
from app.config import settings
from app.database import get_db

router = APIRouter(tags=["services"])


@router.get("/api/services/webs")
async def get_webs(request: Request, db: AsyncSession = Depends(get_db)):
    if settings.GARDUX_DEMO_MODE:
        return {"webs": generate_demo_webs()}

    host_header = request.headers.get("host", "")
    res = await db.execute(
        text(
            "SELECT hostname, target_service, source_type, source_id, last_status_code, is_online, "
            "latency_ms, last_cpu_percent, last_ram_mb, last_ram_limit_mb "
            "FROM web_services ORDER BY hostname"
        )
    )
    rows = res.fetchall()
    webs = []
    for r in rows:
        port_str = r[1].split(":")[-1] if ":" in r[1] else "80"
        src_type = r[2] or "unknown"
        src_id = r[3] or ""
        loc = f"{src_type.upper()} {src_id} • :{port_str}".strip()
        webs.append(
            {
                "hostname": r[0],
                "target_service": r[1],
                "source_type": src_type,
                "source_id": src_id,
                "location": loc,
                "last_status_code": r[4],
                "is_online": bool(r[5]),
                "latency_ms": r[6],
                "last_cpu_percent": r[7],
                "last_ram_mb": r[8],
                "last_ram_limit_mb": r[9],
                "is_this_panel": (host_header.split(":")[0] == r[0]),
            }
        )
    return {"webs": webs}


@router.post("/api/services/webs/sync")
async def trigger_webs_sync(request: Request, db: AsyncSession = Depends(get_db)):
    host_header = request.headers.get("host", "")
    webs = await sync_web_services(db, current_host=host_header)
    return {"ok": True, "count": len(webs), "webs": webs}


@router.post("/api/docker/container/{container_id}/restart")
async def restart_container(container_id: str):
    ok, msg = await restart_docker_container(container_id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=msg)
    return {"ok": True, "message": msg}
