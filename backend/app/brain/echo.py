"""EchoBrain: offline stand-in used when no AI provider is configured.

Lets the whole voice -> brain -> reply pipeline be exercised end-to-end
without network access or API keys.
"""

from __future__ import annotations

import asyncio
from typing import AsyncIterator

from .base import Brain, Message


class EchoBrain(Brain):
    name = "echo"

    async def stream(self, messages: list[Message]) -> AsyncIterator[str]:
        last = messages[-1]["content"] if messages else ""
        reply = (f"You said: {last}. No AI provider is configured; "
                 "set ANTHROPIC_API_KEY or GEMINI_API_KEY in .env.")
        # Stream word by word so the frontend's incremental rendering is exercised.
        for i, word in enumerate(reply.split(" ")):
            yield (" " if i else "") + word
            await asyncio.sleep(0.02)
