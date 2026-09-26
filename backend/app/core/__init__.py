"""Core: assistant state machine and orchestration.

Coordinates the pipeline  voice -> brain -> tasks -> tts  and owns the
assistant's current state (idle / listening / thinking / speaking).
Every other subsystem is called *from* here; none of them call each other.

Public surface:
    AssistantSession   -> per-client orchestrator
"""

from .assistant import AssistantSession

__all__ = ["AssistantSession"]
