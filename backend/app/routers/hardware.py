from fastapi import APIRouter

from app.collectors.host_hardware import collect_host_snapshot, get_disk_smart_info
from app.collectors.mock_generator import generate_demo_disks, generate_demo_host
from app.config import settings

router = APIRouter(prefix="/api/hardware", tags=["hardware"])


@router.get("/disks")
async def get_disks():
    if settings.GARDUX_DEMO_MODE:
        return {"disks": generate_demo_disks(), "demo": True}
    return {"disks": get_disk_smart_info(), "demo": False}


@router.get("/snapshot")
async def get_snapshot():
    if settings.GARDUX_DEMO_MODE:
        return generate_demo_host()
    return await collect_host_snapshot()
