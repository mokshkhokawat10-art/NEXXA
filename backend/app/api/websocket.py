"""WebSocket endpoint (`/ws`).

Single bidirectional channel between the frontend and the backend.

frontend -> backend
    binary frame                  16 kHz mono int16 PCM audio
    {"type": "stop"}              mic was stopped; flush any buffered speech
    {"type": "text", "text"}      typed user message (bypasses STT)

backend -> frontend
    {"type": "ready", "brain": str}
    {"type": "state", "state": "idle"|"listening"|"thinking"|"speaking"}
    {"type": "vad", "speaking": bool}
    {"type": "transcript", "text", "duration_s", "confidence", "latency_ms"}
    {"type": "reply_start"}
    {"type": "reply_delta", "text"}
    {"type": "reply", "text", "latency_ms", "interrupted"}
    {"type": "error", "message": str}

This layer is transport only: it owns no assistant logic.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core import AssistantSession

log = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    client = f"{ws.client.host}:{ws.client.port}" if ws.client else "?"
    log.info("Client connected: %s", client)

    async def emit(msg: dict) -> None:
        await ws.send_text(json.dumps(msg))

    session = AssistantSession(ws.app.state.stt, ws.app.state.brain, emit)
    await emit({"type": "ready", "brain": ws.app.state.brain.name})

    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if (data := message.get("bytes")) is not None:
                await session.feed_audio(data)
            elif (text := message.get("text")) is not None:
                await _handle_control(text, session, emit)
    except WebSocketDisconnect:
        pass
    finally:
        await session.close()
        log.info("Client disconnected: %s", client)


async def _handle_control(text: str, session: AssistantSession, emit) -> None:
    try:
        msg = json.loads(text)
    except json.JSONDecodeError:
        await emit({"type": "error", "message": "invalid JSON"})
        return

    kind = msg.get("type")
    if kind == "stop":
        await session.stop_mic()
    elif kind == "text":
        if not isinstance(msg.get("text"), str):
            await emit({"type": "error", "message": "text message needs a string 'text'"})
            return
        await session.handle_text(msg["text"])
    else:
        await emit({"type": "error", "message": f"unknown message type: {msg.get('type')!r}"})
