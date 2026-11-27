from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.mock_generator import generate_demo_guests
from app.collectors.proxmox_api import ProxmoxClient
from app.config import settings
from app.database import get_db

router = APIRouter(prefix="/api/proxmox", tags=["proxmox"])


@router.get("/guests")
async def list_guests(db: AsyncSession = Depends(get_db)):
    if settings.GARDUX_DEMO_MODE:
        return {"enabled": True, "guests": generate_demo_guests()}

    client = await ProxmoxClient.from_db(db)
    if not client:
        return {"enabled": False, "guests": []}
    try:
        guests = await client.get_guests()
        return {"enabled": True, "guests": guests}
    except Exception as exc:
        return {"enabled": True, "guests": [], "error": str(exc)}


@router.post("/guest/{guest_type}/{vmid}/{action}")
async def control_guest(
    guest_type: Literal["qemu", "lxc"],
    vmid: int,
    action: Literal["start", "shutdown", "reboot"],
    db: AsyncSession = Depends(get_db),
):
    if settings.GARDUX_DEMO_MODE:
        return {"ok": True, "message": f"Demo: {guest_type} {vmid} -> {action}"}

    client = await ProxmoxClient.from_db(db)
    if not client:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Proxmox mode is not configured",
        )
    ok, msg = await client.guest_action(guest_type, vmid, action)
    if not ok:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=msg)
    return {"ok": True, "message": msg}
