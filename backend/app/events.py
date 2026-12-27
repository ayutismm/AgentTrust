"""Authenticated read-only WebSocket event stream backed by durable SQLite audit sequence cursors."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.audit import query_audit
from app.auth import SESSION_COOKIE_NAME, SessionManager, check_origin
from app.config import Settings
from app.db import Database
from app.errors import AppError
from app.seed import NORMAL_SCOPE

ws_router = APIRouter()

MAX_CLIENT_FRAME_BYTES = 1024


@ws_router.websocket("/ws/events")
async def events_websocket(websocket: WebSocket) -> None:
    """Replay committed audit events strictly in sequence order after 'after' cursor."""
    app = websocket.app
    settings: Settings = app.state.settings
    mgr: SessionManager = app.state.session_manager
    db: Database = app.state.db

    # 1. Exact origin validation on upgrade.
    origin = websocket.headers.get("origin")
    try:
        check_origin(origin, settings.allowed_origins_list, require_present=False)
    except AppError:
        await websocket.close(code=1008, reason="Origin rejected")
        return

    # 2. Authenticated operator session cookie required.
    raw_token = websocket.cookies.get(SESSION_COOKIE_NAME)
    op_session = mgr.get_by_token(raw_token)
    if op_session is None:
        await websocket.close(code=1008, reason="Authentication required")
        return

    # 3. Parse replay cursor and optional safe filter scope.
    try:
        after_cursor = max(0, int(websocket.query_params.get("after", "0")))
    except ValueError:
        await websocket.close(code=1008, reason="Invalid cursor")
        return

    scope_param = websocket.query_params.get("scope", NORMAL_SCOPE).strip()
    if scope_param != NORMAL_SCOPE and not scope_param.startswith("lab-"):
        await websocket.close(code=1008, reason="Scope rejected")
        return
    task_filter = websocket.query_params.get("task_id") or None

    await websocket.accept()
    last_seq = after_cursor

    async def _watch_client() -> None:
        # Read-only stream: reject application commands and enforce frame size limit.
        while True:
            msg = await websocket.receive_text()
            if len(msg.encode("utf-8")) > MAX_CLIENT_FRAME_BYTES:
                await websocket.close(code=1009, reason="Frame too large")
                return
            await websocket.send_text(json.dumps({"error": "READ_ONLY_STREAM", "message": "Event stream accepts no commands."}))

    reader_task = asyncio.create_task(_watch_client())
    try:
        while not reader_task.done():
            # Close automatically when session expires or is revoked.
            if mgr.get_by_token(raw_token) is None:
                await websocket.close(code=1008, reason="Session expired")
                return

            with db.read_session() as session:
                batch = query_audit(
                    session,
                    scope_id=scope_param,
                    after=last_seq,
                    task_id=task_filter,
                    limit=50,
                    order="asc",
                )
            for item in batch["items"]:
                await websocket.send_text(json.dumps(item, separators=(",", ":")))
                last_seq = max(last_seq, int(item["seq"]))

            if not batch["has_more"]:
                await asyncio.sleep(0.15)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if not reader_task.done():
            reader_task.cancel()
