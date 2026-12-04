import asyncio
import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from netlab.dashboard.services import build_state_snapshot
from netlab.dashboard.topology import LabGateway

router = APIRouter(tags=["ws"])

STATE_POLL_INTERVAL_SECONDS = 1.5


@router.websocket("/ws/state")
async def stream_state(websocket: WebSocket) -> None:
    gateway: LabGateway = websocket.app.state.gateway
    interval: float = getattr(
        websocket.app.state, "state_poll_interval", STATE_POLL_INTERVAL_SECONDS
    )
    await websocket.accept()
    last_payload: str | None = None
    try:
        while True:
            snapshot = await asyncio.to_thread(build_state_snapshot, gateway)
            encoded = snapshot.model_dump_json()
            if encoded != last_payload:
                await websocket.send_text(encoded)
                last_payload = encoded
            await asyncio.sleep(interval)
    except (WebSocketDisconnect, asyncio.CancelledError):
        with contextlib.suppress(Exception):
            await websocket.close()
