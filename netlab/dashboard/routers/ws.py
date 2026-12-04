import asyncio
import contextlib
import threading

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from netlab.dashboard.services import build_state_snapshot
from netlab.dashboard.topology import LabGateway

router = APIRouter(tags=["ws"])

STATE_POLL_INTERVAL_SECONDS = 1.5


class StateNotifier:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()

    def subscribe(self) -> tuple[asyncio.AbstractEventLoop, asyncio.Event]:
        loop = asyncio.get_running_loop()
        event = asyncio.Event()
        entry = (loop, event)
        with self._lock:
            self._subscribers.add(entry)
        return entry

    def unsubscribe(self, entry: tuple[asyncio.AbstractEventLoop, asyncio.Event]) -> None:
        with self._lock:
            self._subscribers.discard(entry)

    def notify(self) -> None:
        with self._lock:
            targets = list(self._subscribers)
        for loop, event in targets:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(event.set)


@router.websocket("/ws/state")
async def stream_state(websocket: WebSocket) -> None:
    gateway: LabGateway = websocket.app.state.gateway
    interval: float = getattr(
        websocket.app.state, "state_poll_interval", STATE_POLL_INTERVAL_SECONDS
    )
    notifier: StateNotifier | None = getattr(websocket.app.state, "state_notifier", None)
    entry = notifier.subscribe() if notifier is not None else None
    await websocket.accept()
    last_payload: str | None = None
    try:
        while True:
            if entry is not None:
                entry[1].clear()
            snapshot = await asyncio.to_thread(build_state_snapshot, gateway)
            encoded = snapshot.model_dump_json()
            if encoded != last_payload:
                await websocket.send_text(encoded)
                last_payload = encoded
            if entry is None:
                await asyncio.sleep(interval)
            else:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(entry[1].wait(), timeout=interval)
    except (WebSocketDisconnect, asyncio.CancelledError):
        with contextlib.suppress(Exception):
            await websocket.close()
    finally:
        if notifier is not None and entry is not None:
            notifier.unsubscribe(entry)
