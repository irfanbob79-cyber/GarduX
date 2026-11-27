from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from sqlalchemy import text

from app.database import async_session_factory
from app.security import SESSION_COOKIE_NAME, verify_session_token
from app.services.scheduler import build_metrics_payload, ws_manager

router = APIRouter(tags=["metrics"])


@router.websocket("/ws/metrics")
async def websocket_metrics(websocket: WebSocket):
    async with async_session_factory() as db:
        res = await db.execute(text("SELECT session_ttl_hours FROM auth_config WHERE id = 1"))
        row = res.fetchone()
        ttl_hours = int(row[0]) if row else 24

    token = websocket.cookies.get(SESSION_COOKIE_NAME, "")
    if not row or not verify_session_token(token, max_age_hours=ttl_hours):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await ws_manager.connect(websocket)
    try:
        initial = await build_metrics_payload()
        await websocket.send_json(initial)
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)
