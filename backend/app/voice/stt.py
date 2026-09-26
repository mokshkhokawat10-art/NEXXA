"""Speech-to-text engines.

`SpeechToText` is the interface the rest of the backend depends on.
`WhisperSTT` is the default implementation (faster-whisper, local CPU).
Swap engines by implementing `transcribe()` and changing `create_stt()`.
"""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)


@dataclass
class Transcript:
    text: str
    duration_s: float          # length of the audio that was transcribed
    confidence: float          # 0..1, engine-specific best effort


class SpeechToText(ABC):
    """Blocking interface. Callers run it in a worker thread."""

    @abstractmethod
    def load(self) -> None:
        """Load model weights. Called once at startup."""

    @abstractmethod
    def transcribe(self, pcm16: np.ndarray) -> Transcript | None:
        """Transcribe 16 kHz mono int16 PCM. Returns None if nothing was said."""


class WhisperSTT(SpeechToText):
    """faster-whisper on CPU. Model is downloaded on first use and cached."""

    # Whisper is prone to inventing these on silence / breath noise.
    _HALLUCINATIONS = {
        "thank you.", "thanks for watching.", "thank you for watching.",
        "you", "bye.", ".", "", "thanks.",
    }

    def __init__(self, model_size: str = "small.en", device: str = "cpu",
                 compute_type: str = "int8") -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self._model = None

    def load(self) -> None:
        from faster_whisper import WhisperModel  # imported lazily: slow

        log.info("Loading whisper model %s (%s/%s)...",
                 self.model_size, self.device, self.compute_type)
        self._model = WhisperModel(self.model_size, device=self.device,
                                   compute_type=self.compute_type)
        log.info("Whisper model ready.")

    def transcribe(self, pcm16: np.ndarray) -> Transcript | None:
        if self._model is None:
            raise RuntimeError("WhisperSTT.load() was not called")

        audio = pcm16.astype(np.float32) / 32768.0
        duration = len(audio) / 16_000

        segments, _info = self._model.transcribe(
            audio,
            language="en",
            beam_size=1,
            vad_filter=True,          # trims leading/trailing non-speech
            initial_prompt="NEXXA.",  # vocabulary hint so the name is spelled right
            condition_on_previous_text=False,
            without_timestamps=True,
        )

        texts: list[str] = []
        no_speech: list[float] = []
        for seg in segments:
            if seg.text.strip():
                texts.append(seg.text.strip())
                no_speech.append(seg.no_speech_prob)

        text = " ".join(texts).strip()
        if not text or text.lower() in self._HALLUCINATIONS:
            return None

        confidence = 1.0 - (sum(no_speech) / len(no_speech)) if no_speech else 0.0
        if confidence < 0.4:
            log.debug("Dropping low-confidence transcript %r (%.2f)", text, confidence)
            return None

        return Transcript(text=text, duration_s=duration, confidence=confidence)


def create_stt() -> SpeechToText:
    """Factory. Env override: NEXXA_STT_MODEL=tiny.en|base.en|small.en|medium.en"""
    return WhisperSTT(model_size=os.environ.get("NEXXA_STT_MODEL", "small.en"))
