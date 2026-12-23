"""WebSocket endpoint streaming real-time job progress and sweep point updates (DESIGN.md § 6)."""

from __future__ import annotations

import asyncio
import queue

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from vdes_sim.api.jobs import JobManager

ws_router = APIRouter(prefix="/api/v1", tags=["vdes-sim-ws"])

_TERMINAL_EVENT_TYPES = frozenset({"completed", "error", "cancelled"})


@ws_router.websocket("/ws/jobs/{job_id}")
async def job_progress_websocket(websocket: WebSocket, job_id: str) -> None:
    """Stream progress, point_done, and terminal events for job_id until completion."""
    await websocket.accept()
    mgr: JobManager = websocket.app.state.job_manager
    sub = mgr.subscribe(job_id)
    if sub is None:
        await websocket.send_json({"type": "error", "job_id": job_id, "error": "Job not found"})
        await websocket.close(code=4404)
        return

    backlog, live_q = sub
    try:
        # Flush backlog events first (guarantees terminal events are delivered even if job finished fast)
        for ev in backlog:
            await websocket.send_json(ev)
            if ev.get("type") in _TERMINAL_EVENT_TYPES:
                await websocket.close()
                return

        # Stream live updates from background thread queue
        while True:
            try:
                ev = live_q.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.02)
                continue
            await websocket.send_json(ev)
            if ev.get("type") in _TERMINAL_EVENT_TYPES:
                await websocket.close()
                return
    except WebSocketDisconnect:
        pass
    finally:
        mgr.unsubscribe(job_id, live_q)
