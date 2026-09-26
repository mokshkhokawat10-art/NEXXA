"""AI brain: turns user text (plus memory context) into an assistant response.

Decides whether the response is plain conversation or a request to run a task.
The underlying model/provider is swappable.

Public surface:
    Brain, Message     -> interface + message shape
    create_brain()     -> Brain   (provider factory, called once at startup)

Env:
    NEXXA_BRAIN=claude|gemini|echo  force a provider (default: the first of
                                    claude, gemini whose credentials are
                                    present, otherwise echo)
    NEXXA_BRAIN_MODEL               model id for the chosen provider
                                    (claude default: claude-opus-5,
                                     gemini default: gemini-3.1-flash-lite)
    NEXXA_GEMINI_THINKING           minimal|low|medium|high|off (gemini only)
    ANTHROPIC_API_KEY               credentials for the claude provider
    GEMINI_API_KEY                  credentials for the gemini provider
"""

from __future__ import annotations

import logging
import os

from . import claude, gemini
from .base import Brain, Message
from .claude import ClaudeBrain
from .echo import EchoBrain
from .gemini import GeminiBrain

log = logging.getLogger(__name__)

__all__ = ["Brain", "Message", "ClaudeBrain", "GeminiBrain", "EchoBrain", "create_brain"]

# Provider name -> (module with has_credentials/DEFAULT_MODEL, class, key hint).
_PROVIDERS = {
    "claude": (claude, ClaudeBrain, "ANTHROPIC_API_KEY"),
    "gemini": (gemini, GeminiBrain, "GEMINI_API_KEY"),
}


def create_brain() -> Brain:
    choice = os.environ.get("NEXXA_BRAIN", "").lower()
    if not choice:
        choice = next((name for name, (mod, _, _) in _PROVIDERS.items()
                       if mod.has_credentials()), "echo")

    if choice in _PROVIDERS:
        mod, cls, key_hint = _PROVIDERS[choice]
        if not mod.has_credentials():
            log.warning("NEXXA_BRAIN=%s but no %s found; requests will fail until it is set.",
                        choice, key_hint)
        brain = cls(model=os.environ.get("NEXXA_BRAIN_MODEL", mod.DEFAULT_MODEL))
    elif choice == "echo":
        log.warning("No AI provider configured — using EchoBrain. "
                    "Set ANTHROPIC_API_KEY or GEMINI_API_KEY in .env.")
        brain = EchoBrain()
    else:
        raise ValueError(f"Unknown NEXXA_BRAIN={choice!r} (expected claude|gemini|echo)")

    log.info("Brain: %s", brain.name)
    return brain
