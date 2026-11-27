import os
import sys
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, status
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app.collectors.host_hardware import collect_host_snapshot, get_disk_smart_info

AGENT_KEY = os.getenv("GARDUX_AGENT_KEY", "")
AGENT_PORT = int(os.getenv("GARDUX_AGENT_PORT", "9105"))

app = FastAPI(title="GarduX Host Telemetry Agent", version="1.0.0")


def _check_key(x_agent_key: str | None) -> None:
    if AGENT_KEY and x_agent_key != AGENT_KEY:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid X-Agent-Key")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/metrics/host")
async def host_metrics(x_agent_key: str | None = Header(default=None)):
    _check_key(x_agent_key)
    return await collect_host_snapshot()


@app.get("/metrics/disks")
async def disk_metrics(x_agent_key: str | None = Header(default=None)):
    _check_key(x_agent_key)
    return {"disks": get_disk_smart_info()}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=AGENT_PORT)
