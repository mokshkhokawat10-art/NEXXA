"""VoiceSession: one per connected client.

Glues the segmenter and the STT engine together:
    PCM bytes -> UtteranceSegmenter -> utterance -> STT (worker thread) -> callback

Everything here is transport-agnostic; the WebSocket layer just feeds bytes
in and forwards the emitted messages out.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable

import numpy as np

from .stt import SpeechToText
from .vad import UtteranceSegmenter, VadConfig

log = logging.getLogger(__name__)

Emit = Callable[[dict], Awaitable[None]]
OnTranscript = Callable[[str], Awaitable[None]]


class VoiceSession:
    def __init__(self, stt: SpeechToText, emit: Emit,
                 on_transcript: OnTranscript | None = None) -> None:
        """
        emit           sends a JSON message to the client
        on_transcript  optional hook called with each final transcript text,
                       after the `transcript` message was emitted (the core
                       uses it to feed the brain)
        """
        self._stt = stt
        self._emit = emit
        self._on_transcript = on_transcript
        self._segmenter = UtteranceSegmenter(VadConfig())
        self._tasks: set[asyncio.Task] = set()

    async def feed_audio(self, pcm_bytes: bytes) -> None:
        for ev in self._segmenter.feed(pcm_bytes):
            await self._handle(ev)

    async def stop(self) -> None:
        """User stopped the mic: transcribe whatever is still buffered."""
        for ev in self._segmenter.flush():
            await self._handle(ev)

    async def close(self) -> None:
        for t in self._tasks:
            t.cancel()

    # -- internals --------------------------------------------------------

    async def _handle(self, ev) -> None:
        if ev.kind == "speech_start":
            await self._emit({"type": "vad", "speaking": True})
        elif ev.kind == "speech_end":
            await self._emit({"type": "vad", "speaking": False})
        elif ev.kind == "utterance":
            # Don't block the audio stream while transcribing.
            task = asyncio.create_task(self._transcribe(ev.audio))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _transcribe(self, audio: np.ndarray) -> None:
        started = time.perf_counter()
        try:
            result = await asyncio.to_thread(self._stt.transcribe, audio)
        except Exception as exc:  # noqa: BLE001 - surface to client, keep session alive
            log.exception("STT failed")
            await self._emit({"type": "error", "message": f"STT failed: {exc}"})
            return

        latency_ms = int((time.perf_counter() - started) * 1000)
        if result is None:
            log.debug("Utterance produced no text (%.1fs audio)", len(audio) / 16_000)
            return

        log.info("Transcript (%dms): %s", latency_ms, result.text)
        await self._emit({
            "type": "transcript",
            "text": result.text,
            "duration_s": round(result.duration_s, 2),
            "confidence": round(result.confidence, 2),
            "latency_ms": latency_ms,
        })
        if self._on_transcript is not None:
            await self._on_transcript(result.text)
