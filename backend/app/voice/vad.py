"""Energy-based voice activity detection and utterance segmentation.

Consumes a stream of 16 kHz mono int16 PCM and emits complete utterances
(speech bounded by silence). Deliberately dependency-free and simple: the
STT engine does its own finer VAD; this only decides *when* to transcribe.

The threshold adapts to the room: a slow-moving noise floor is tracked
while nobody is speaking, and speech is anything clearly above it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

SAMPLE_RATE = 16_000
FRAME_MS = 20
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 320


@dataclass
class VadConfig:
    # Speech must exceed the noise floor by this many dB.
    speech_margin_db: float = 10.0
    # ...and never be quieter than this absolute level (dBFS).
    min_speech_db: float = -48.0
    # Consecutive loud frames required to open an utterance.
    start_frames: int = 3            # 60 ms
    # Trailing silence that closes an utterance.
    end_silence_ms: int = 700
    # Audio kept from *before* speech was detected so onsets aren't clipped.
    preroll_ms: int = 300
    # Utterances shorter than this are discarded (clicks, coughs).
    min_utterance_ms: int = 300
    # Hard cap: force a cut so a monologue is still transcribed in chunks.
    max_utterance_ms: int = 20_000
    # Noise-floor EMA smoothing (per frame, only while silent).
    noise_alpha: float = 0.05


@dataclass
class VadEvent:
    kind: str                       # "speech_start" | "speech_end" | "utterance"
    audio: np.ndarray | None = None  # int16 PCM, only for "utterance"
    level_db: float = 0.0


def _rms_db(frame: np.ndarray) -> float:
    if frame.size == 0:
        return -100.0
    rms = np.sqrt(np.mean(frame.astype(np.float32) ** 2))
    return 20.0 * np.log10(max(rms, 1e-5) / 32768.0)


@dataclass
class UtteranceSegmenter:
    cfg: VadConfig = field(default_factory=VadConfig)

    _pending: bytearray = field(default_factory=bytearray, init=False)
    _preroll: list[np.ndarray] = field(default_factory=list, init=False)
    _utterance: list[np.ndarray] = field(default_factory=list, init=False)
    _in_speech: bool = field(default=False, init=False)
    _loud_run: int = field(default=0, init=False)
    _silent_ms: int = field(default=0, init=False)
    _speech_ms: int = field(default=0, init=False)
    _noise_db: float = field(default=-60.0, init=False)

    # -- public -----------------------------------------------------------

    def feed(self, pcm_bytes: bytes) -> list[VadEvent]:
        """Push raw int16 bytes; get back zero or more events."""
        self._pending.extend(pcm_bytes)
        events: list[VadEvent] = []
        frame_bytes = FRAME_SAMPLES * 2
        while len(self._pending) >= frame_bytes:
            chunk = bytes(self._pending[:frame_bytes])
            del self._pending[:frame_bytes]
            frame = np.frombuffer(chunk, dtype=np.int16)
            events.extend(self._process_frame(frame))
        return events

    def flush(self) -> list[VadEvent]:
        """Close any open utterance (e.g. user pressed stop)."""
        if not self._in_speech:
            return []
        return self._close_utterance()

    @property
    def noise_floor_db(self) -> float:
        return self._noise_db

    # -- internals --------------------------------------------------------

    def _process_frame(self, frame: np.ndarray) -> list[VadEvent]:
        cfg = self.cfg
        level = _rms_db(frame)
        threshold = max(self._noise_db + cfg.speech_margin_db, cfg.min_speech_db)
        loud = level > threshold
        events: list[VadEvent] = []

        if not self._in_speech:
            # Track room noise only while silent.
            self._noise_db += cfg.noise_alpha * (level - self._noise_db)

            self._preroll.append(frame)
            max_preroll = cfg.preroll_ms // FRAME_MS
            if len(self._preroll) > max_preroll:
                self._preroll.pop(0)

            self._loud_run = self._loud_run + 1 if loud else 0
            if self._loud_run >= cfg.start_frames:
                self._in_speech = True
                self._utterance = list(self._preroll)
                self._preroll = []
                self._speech_ms = 0     # pre-roll is context, not speech
                self._silent_ms = 0
                events.append(VadEvent("speech_start", level_db=level))
            return events

        # In speech.
        self._utterance.append(frame)
        self._speech_ms += FRAME_MS
        self._silent_ms = 0 if loud else self._silent_ms + FRAME_MS

        total_ms = len(self._utterance) * FRAME_MS
        if self._silent_ms >= cfg.end_silence_ms or total_ms >= cfg.max_utterance_ms:
            events.extend(self._close_utterance(level))
        return events

    def _close_utterance(self, level: float = -100.0) -> list[VadEvent]:
        audio = np.concatenate(self._utterance) if self._utterance else np.zeros(0, np.int16)
        spoken_ms = self._speech_ms - self._silent_ms
        self._in_speech = False
        self._utterance = []
        self._loud_run = 0
        self._speech_ms = 0
        self._silent_ms = 0

        events = [VadEvent("speech_end", level_db=level)]
        if spoken_ms >= self.cfg.min_utterance_ms:
            events.append(VadEvent("utterance", audio=audio, level_db=level))
        return events
