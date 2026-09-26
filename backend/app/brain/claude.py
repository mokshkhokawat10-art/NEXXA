"""ClaudeBrain: Anthropic Claude via the official SDK, streamed.

Replies are streamed token-by-token so the frontend (and later TTS) can
start before the whole answer exists.
"""

from __future__ import annotations

import logging
import os
from typing import AsyncIterator

import anthropic

from .base import Brain, Message
from .prompt import SYSTEM_PROMPT

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5"


class ClaudeBrain(Brain):
    def __init__(self, model: str = DEFAULT_MODEL, api_key: str | None = None,
                 max_tokens: int = 1024, effort: str = "low") -> None:
        self.model = model
        self.max_tokens = max_tokens
        self.effort = effort
        self.name = f"claude:{model}"
        # api_key=None lets the SDK resolve credentials from the environment.
        self._client = anthropic.AsyncAnthropic(api_key=api_key)

    async def stream(self, messages: list[Message]) -> AsyncIterator[str]:
        async with self._client.beta.messages.stream(
            model=self.model,
            max_tokens=self.max_tokens,
            system=[{"type": "text", "text": SYSTEM_PROMPT,
                     "cache_control": {"type": "ephemeral"}}],
            messages=list(messages),
            # Chat is latency-sensitive; low effort keeps replies snappy.
            output_config={"effort": self.effort},
            # If a safety classifier declines, the API re-runs the request on
            # a fallback model inside the same call instead of going silent.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            async for text in stream.text_stream:
                yield text

            final = await stream.get_final_message()

        if final.stop_reason == "refusal":
            log.warning("Claude refused: %s",
                        final.stop_details.explanation if final.stop_details else "?")
            yield "I can't help with that one."
        elif final.stop_reason == "max_tokens":
            log.warning("Reply truncated at max_tokens=%d", self.max_tokens)

        u = final.usage
        log.debug("usage in=%d out=%d cache_read=%s", u.input_tokens, u.output_tokens,
                  getattr(u, "cache_read_input_tokens", None))


def has_credentials() -> bool:
    """True if the SDK will be able to authenticate without asking."""
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
