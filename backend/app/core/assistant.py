"""AssistantSession: one per connected client. Drives the pipeline

    audio/text -> voice (STT) -> brain -> [tasks] -> [tts] -> messages

and owns the assistant state (idle / listening / thinking / speaking).
Transport-agnostic: the WebSocket layer feeds input in and forwards the
emitted messages out.

Messages emitted (in addition to the voice layer's `vad` / `transcript`):
    {"type": "state", "state": "idle"|"listening"|"thinking"|"speaking"}
    {"type": "reply_start"}
    {"type": "reply_delta", "text": str}         incremental reply text
    {"type": "reply", "text": str, "latency_ms": int, "interrupted": bool}
    {"type": "error", "message": str}
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable

from app.brain import Brain, Message
from app.voice import SpeechToText, VoiceSession

log = logging.getLogger(__name__)

Emit = Callable[[dict], Awaitable[None]]

IDLE, LISTENING, THINKING, SPEAKING = "idle", "listening", "thinking", "speaking"


class AssistantSession:
    def __init__(self, stt: SpeechToText, brain: Brain, emit: Emit,
                 max_history: int = 40) -> None:
        self._brain = brain
        self._emit = emit
        self._max_history = max_history
        self._state = IDLE
        # Session-scoped conversation history. Persistent memory (phase 7)
        # will replace this with the memory subsystem.
        self._history: list[Message] = []
        self._reply_task: asyncio.Task | None = None
        self._voice = VoiceSession(stt, self._on_voice_message, on_transcript=self.handle_text)

    @property
    def state(self) -> str:
        return self._state

    @property
    def history(self) -> list[Message]:
        return list(self._history)

    # -- input ------------------------------------------------------------

    async def feed_audio(self, pcm_bytes: bytes) -> None:
        await self._voice.feed_audio(pcm_bytes)

    async def stop_mic(self) -> None:
        await self._voice.stop()
        if self._state == LISTENING:
            await self._set_state(IDLE)

    async def handle_text(self, text: str) -> None:
        """A complete user utterance (from STT or typed). Starts a reply."""
        text = text.strip()
        if not text:
            return
        # Barge-in: a new utterance cancels whatever we were still answering.
        await self._cancel_reply()
        self._history.append({"role": "user", "content": text})
        self._trim_history()
        self._reply_task = asyncio.create_task(self._reply())

    async def close(self) -> None:
        await self._cancel_reply()
        await self._voice.close()

    # -- internals --------------------------------------------------------

    async def _on_voice_message(self, msg: dict) -> None:
        """Pass-through for the voice layer, with state tracking on the side."""
        await self._emit(msg)
        if msg.get("type") == "vad":
            if msg["speaking"]:
                await self._set_state(LISTENING)
            elif self._state == LISTENING:
                await self._set_state(IDLE)

    async def _reply(self) -> None:
        started = time.perf_counter()
        parts: list[str] = []
        interrupted = False
        await self._set_state(THINKING)
        await self._emit({"type": "reply_start"})
        try:
            async for chunk in self._brain.stream(self._history):
                parts.append(chunk)
                await self._emit({"type": "reply_delta", "text": chunk})
        except asyncio.CancelledError:
            interrupted = True
        except Exception as exc:  # noqa: BLE001 - surface to client, keep session alive
            log.exception("Brain failed")
            await self._emit({"type": "error", "message": f"Brain failed: {exc}"})
            self._history.pop()   # drop the unanswered user turn
            await self._set_state(IDLE)
            return

        text = "".join(parts).strip()
        latency_ms = int((time.perf_counter() - started) * 1000)
        if text:
            # A partial reply the user already saw is still context.
            self._history.append({"role": "assistant", "content": text})
        else:
            self._history.pop()
        log.info("Reply (%dms%s): %s", latency_ms, ", interrupted" if interrupted else "", text)
        await self._emit({"type": "reply", "text": text, "latency_ms": latency_ms,
                          "interrupted": interrupted})
        # TTS (phase 4) will hold SPEAKING here until playback finishes.
        await self._set_state(IDLE)

    async def _cancel_reply(self) -> None:
        task, self._reply_task = self._reply_task, None
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - e.g. emit on a closed socket
            log.debug("Reply task failed while being cancelled", exc_info=True)

    async def _set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        await self._emit({"type": "state", "state": state})

    def _trim_history(self) -> None:
        if len(self._history) > self._max_history:
            del self._history[: len(self._history) - self._max_history]
            # Never start history mid-exchange with an assistant turn.
            while self._history and self._history[0]["role"] != "user":
                self._history.pop(0)
