import os
from pathlib import Path
from urllib.parse import urlparse

import httpx
import psutil

from app.config import settings


def parse_host_port(target_service: str) -> tuple[str, int]:
    parsed = urlparse(target_service if "://" in target_service else f"http://{target_service}")
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return host, port


async def _match_docker_container(port: int) -> dict | None:
    sock_path = "/var/run/docker.sock"
    if not os.path.exists(sock_path):
        return None
    try:
        transport = httpx.AsyncHTTPTransport(uds=sock_path)
        async with httpx.AsyncClient(transport=transport, base_url="http://docker", timeout=2.5) as client:
            resp = await client.get("/containers/json")
            if resp.status_code != 200:
                return None
            for c in resp.json():
                ports = c.get("Ports", [])
                if any(p.get("PublicPort") == port for p in ports):
                    cid = c["Id"]
                    stats_resp = await client.get(f"/containers/{cid}/stats?stream=false")
                    cpu_pct = 0.0
                    ram_mb = 0.0
                    ram_limit_mb = 0.0
                    if stats_resp.status_code == 200:
                        st = stats_resp.json()
                        cpu_delta = st.get("cpu_stats", {}).get("cpu_usage", {}).get("total_usage", 0) - st.get("precpu_stats", {}).get("cpu_usage", {}).get("total_usage", 0)
                        sys_delta = st.get("cpu_stats", {}).get("system_cpu_usage", 0) - st.get("precpu_stats", {}).get("system_cpu_usage", 0)
                        cpus = st.get("cpu_stats", {}).get("online_cpus") or 1
                        if sys_delta > 0 and cpu_delta > 0:
                            cpu_pct = round((cpu_delta / sys_delta) * cpus * 100.0, 1)
                        mem_usage = st.get("memory_stats", {}).get("usage", 0)
                        mem_limit = st.get("memory_stats", {}).get("limit", 0)
                        ram_mb = round(mem_usage / (1024**2), 1)
                        ram_limit_mb = round(mem_limit / (1024**2), 1)
                    return {
                        "source_type": "docker",
                        "source_id": cid[:12],
                        "location": f"Docker • :{port}",
                        "cpu_percent": cpu_pct,
                        "ram_mb": ram_mb,
                        "ram_limit_mb": ram_limit_mb,
                    }
    except Exception:
        return None
    return None


def _match_os_process(port: int) -> dict | None:
    try:
        for conn in psutil.net_connections(kind="inet"):
            if conn.status == "LISTEN" and conn.laddr and conn.laddr.port == port and conn.pid:
                proc = psutil.Process(conn.pid)
                procs = [proc] + proc.children(recursive=True)
                total_cpu = 0.0
                total_rss = 0
                for p in procs:
                    try:
                        total_cpu += p.cpu_percent(interval=None)
                        total_rss += p.memory_info().rss
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
                return {
                    "source_type": "process",
                    "source_id": str(conn.pid),
                    "location": f"PID {conn.pid} ({proc.name()}) • :{port}",
                    "cpu_percent": round(total_cpu, 1),
                    "ram_mb": round(total_rss / (1024**2), 1),
                    "ram_limit_mb": round(psutil.virtual_memory().total / (1024**2), 1),
                }
    except Exception:
        return None
    return None


async def map_service_resource(target_service: str, proxmox_guests: list[dict] | None = None) -> dict:
    host, port = parse_host_port(target_service)

    # 1. Proxmox Guest IP Match
    if proxmox_guests:
        for g in proxmox_guests:
            if g.get("ip") and g["ip"] == host:
                src_type = "proxmox_lxc" if g["type"] == "lxc" else "proxmox_vm"
                label = "LXC" if g["type"] == "lxc" else "VM"
                return {
                    "source_type": src_type,
                    "source_id": str(g["vmid"]),
                    "location": f"{label} {g['vmid']} • :{port}",
                    "cpu_percent": g.get("cpu", 0.0),
                    "ram_mb": g.get("mem_mb", 0.0),
                    "ram_limit_mb": g.get("maxmem_mb", 0.0),
                }

    # 2. Local Docker Container Match
    if host in ("127.0.0.1", "localhost", "0.0.0.0"):
        docker_match = await _match_docker_container(port)
        if docker_match:
            return docker_match

        # 3. Local OS Process Match
        proc_match = _match_os_process(port)
        if proc_match:
            return proc_match

    # 4. Fallback
    return {
        "source_type": "unknown",
        "source_id": "",
        "location": f"Shared Host Process • :{port}",
        "cpu_percent": None,
        "ram_mb": None,
        "ram_limit_mb": None,
    }


async def restart_docker_container(container_id: str) -> tuple[bool, str]:
    if settings.GARDUX_DEMO_MODE:
        return True, f"Demo: Docker container {container_id} restarted"
    sock_path = "/var/run/docker.sock"
    if not Path(sock_path).exists():
        return False, "Docker socket not available"
    try:
        transport = httpx.AsyncHTTPTransport(uds=sock_path)
        async with httpx.AsyncClient(transport=transport, base_url="http://docker", timeout=10.0) as client:
            resp = await client.post(f"/containers/{container_id}/restart")
            if resp.status_code in (204, 200):
                return True, f"Container {container_id} restarted"
            return False, f"Docker returned {resp.status_code}"
    except Exception as exc:
        return False, str(exc)
