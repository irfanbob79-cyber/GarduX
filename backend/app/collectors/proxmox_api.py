import ipaddress
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.mock_generator import generate_demo_guests
from app.config import settings
from app.security import decrypt_value


def _is_usable_ipv4(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str.split("/")[0])
        return ip_obj.version == 4 and not ip_obj.is_loopback and not ip_obj.is_link_local
    except ValueError:
        return False


class ProxmoxClient:
    def __init__(self, base_url: str, node: str, token_id: str, token_secret: str, verify_ssl: bool = False):
        self.base_url = base_url.rstrip("/")
        self.node = node or "pve"
        self.headers = {"Authorization": f"PVEAPIToken={token_id}={token_secret}"}
        self.verify_ssl = verify_ssl

    @classmethod
    async def from_db(cls, db: AsyncSession) -> "ProxmoxClient | None":
        res = await db.execute(text("SELECT key, value, is_encrypted FROM settings"))
        cfg: dict[str, str] = {}
        for k, v, is_enc in res.fetchall():
            cfg[k] = decrypt_value(v) if is_enc else v
        if cfg.get("server_mode") != "proxmox" or not cfg.get("proxmox_url") or not cfg.get("proxmox_token_id"):
            return None
        return cls(
            base_url=cfg["proxmox_url"],
            node=cfg.get("proxmox_node", "pve"),
            token_id=cfg["proxmox_token_id"],
            token_secret=cfg.get("proxmox_token_secret", ""),
            verify_ssl=cfg.get("proxmox_verify_ssl", "false").lower() == "true",
        )

    async def _get(self, path: str) -> dict | list | None:
        url = f"{self.base_url}/api2/json{path}"
        async with httpx.AsyncClient(verify=self.verify_ssl, timeout=5.0) as client:
            resp = await client.get(url, headers=self.headers)
            if resp.status_code == 200:
                return resp.json().get("data")
        return None

    async def _post(self, path: str) -> tuple[bool, str]:
        url = f"{self.base_url}/api2/json{path}"
        async with httpx.AsyncClient(verify=self.verify_ssl, timeout=8.0) as client:
            resp = await client.post(url, headers=self.headers)
            if resp.status_code in (200, 202):
                return True, "ok"
            return False, f"Proxmox returned {resp.status_code}: {resp.text[:200]}"

    async def get_lxc_ip(self, vmid: int) -> str:
        data = await self._get(f"/nodes/{self.node}/lxc/{vmid}/interfaces")
        if isinstance(data, list):
            for iface in data:
                inet = iface.get("inet") or ""
                if inet and _is_usable_ipv4(inet):
                    return inet.split("/")[0]
        return ""

    async def get_qemu_ip(self, vmid: int) -> str:
        data = await self._get(f"/nodes/{self.node}/qemu/{vmid}/agent/network-get-interfaces")
        if isinstance(data, dict):
            for iface in data.get("result", []):
                for addr in iface.get("ip-addresses", []):
                    ip_val = addr.get("ip-address", "")
                    if addr.get("ip-address-type") == "ipv4" and _is_usable_ipv4(ip_val):
                        return ip_val
        return ""

    async def get_guests(self) -> list[dict]:
        if settings.GARDUX_DEMO_MODE:
            return generate_demo_guests()

        guests: list[dict] = []
        lxc_list = await self._get(f"/nodes/{self.node}/lxc") or []
        for item in lxc_list:
            vmid = int(item.get("vmid", 0))
            st = item.get("status", "stopped")
            ip = await self.get_lxc_ip(vmid) if st == "running" else ""
            guests.append(
                {
                    "vmid": vmid,
                    "name": item.get("name", f"lxc-{vmid}"),
                    "type": "lxc",
                    "status": st,
                    "ip": ip,
                    "cpu": round(float(item.get("cpu", 0.0)) * 100.0, 1),
                    "mem_mb": round(float(item.get("mem", 0.0)) / (1024**2), 1),
                    "maxmem_mb": round(float(item.get("maxmem", 0.0)) / (1024**2), 1),
                    "disk_gb": round(float(item.get("maxdisk", 0.0)) / (1024**3), 1),
                    "uptime": int(item.get("uptime", 0)),
                }
            )

        qemu_list = await self._get(f"/nodes/{self.node}/qemu") or []
        for item in qemu_list:
            vmid = int(item.get("vmid", 0))
            st = item.get("status", "stopped")
            ip = await self.get_qemu_ip(vmid) if st == "running" else ""
            guests.append(
                {
                    "vmid": vmid,
                    "name": item.get("name", f"vm-{vmid}"),
                    "type": "qemu",
                    "status": st,
                    "ip": ip,
                    "cpu": round(float(item.get("cpu", 0.0)) * 100.0, 1),
                    "mem_mb": round(float(item.get("mem", 0.0)) / (1024**2), 1),
                    "maxmem_mb": round(float(item.get("maxmem", 0.0)) / (1024**2), 1),
                    "disk_gb": round(float(item.get("maxdisk", 0.0)) / (1024**3), 1),
                    "uptime": int(item.get("uptime", 0)),
                }
            )

        return sorted(guests, key=lambda g: g["vmid"])

    async def get_storage_pools(self) -> list[dict]:
        if settings.GARDUX_DEMO_MODE:
            return []
        data = await self._get(f"/nodes/{self.node}/storage") or []
        pools: list[dict] = []
        for s in data:
            if not s.get("enabled", 1):
                continue
            total = float(s.get("total", 0) or 0)
            used = float(s.get("used", 0) or 0)
            avail = float(s.get("avail", 0) or 0)
            if total <= 0:
                continue
            pools.append(
                {
                    "mount": f"pve:{s.get('storage', 'unknown')}",
                    "device": s.get("content", "pve"),
                    "fstype": s.get("type", "pve"),
                    "total_gb": round(total / (1024**3), 2),
                    "used_gb": round(used / (1024**3), 2),
                    "free_gb": round(avail / (1024**3), 2),
                    "percent": round((used / total) * 100.0, 1) if total > 0 else 0.0,
                }
            )
        return pools

    async def guest_action(self, guest_type: str, vmid: int, action: str) -> tuple[bool, str]:
        if settings.GARDUX_DEMO_MODE:
            return True, f"Demo: {guest_type}/{vmid} {action} triggered"
        return await self._post(f"/nodes/{self.node}/{guest_type}/{vmid}/status/{action}")
