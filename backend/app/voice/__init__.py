"""Voice input: receives audio from the frontend and performs speech-to-text.

Public surface:
    create_stt()   -> SpeechToText   (engine factory; load() once at startup)
    VoiceSession   -> per-client pipeline: PCM bytes -> VAD -> STT -> messages

Audio contract: 16 kHz, mono, int16 little-endian PCM.
"""

from .session import VoiceSession
from .stt import SpeechToText, Transcript, create_stt

__all__ = ["VoiceSession", "SpeechToText", "Transcript", "create_stt"]
