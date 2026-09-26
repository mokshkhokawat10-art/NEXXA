"""GeminiBrain: Google Gemini via the official `google-genai` SDK, streamed.

Same contract as ClaudeBrain: the conversation goes in, reply text comes
out incrementally. The API key stays on the server — it is read from the
environment here and never leaves this process (the frontend only ever sees
`Brain.name`).
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
from typing import AsyncIterator

from google import genai
from google.genai import types

from app import tasks

from .base import Brain, Message
from .prompt import SYSTEM_PROMPT

log = logging.getLogger(__name__)

# A voice assistant needs a fast first token far more than deep reasoning.
# Measured 2026-09: flash-lite answers in ~2 s; the larger Flash models with
# their default thinking took 20-30 s. Override with NEXXA_BRAIN_MODEL.
DEFAULT_MODEL = "gemini-3.1-flash-lite"

# How much the model may "think" before answering: minimal|low|medium|high,
# or "off" to leave the model's default. Env: NEXXA_GEMINI_THINKING.
DEFAULT_THINKING = "minimal"

KEY_VARS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")

# How many times a single turn may call tools before we force an answer.
# One round covers everything registered today; the cap just stops a loop.
MAX_TOOL_ROUNDS = 3

# A 503 means the model is momentarily overloaded, not that the request was
# wrong, so the same request is worth sending again after a short pause.
# Finite on purpose: a voice assistant that keeps retrying just leaves the
# user listening to silence, so after this many retries we say so instead.
MAX_503_RETRIES = 2
RETRY_BASE_S = 0.5
RETRY_CAP_S = 4.0

# Spoken when the model is still overloaded after those retries. The turn
# ends normally with this text, so the session keeps the exchange in its
# history instead of the turn being discarded as a failure.
OVERLOADED_REPLY = ("Sorry, my language service is busy right now. "
                    "Give it a few seconds and ask me again.")

# Gemini's name for the assistant role.
_ROLE = {"user": "user", "assistant": "model"}


class GeminiBrain(Brain):
    def __init__(self, model: str = DEFAULT_MODEL, api_key: str | None = None,
                 max_tokens: int = 1024, thinking: str | None = None) -> None:
        self.model = model
        self.max_tokens = max_tokens
        self.name = f"gemini:{model}"
        # api_key=None lets the SDK resolve GEMINI_API_KEY / GOOGLE_API_KEY itself.
        self._client = genai.Client(api_key=api_key)
        thinking = (thinking or os.environ.get("NEXXA_GEMINI_THINKING") or DEFAULT_THINKING).lower()
        self._config = self._make_config(thinking)
        # Not every model accepts every thinking level; on a 400 we fall back
        # to the model's default once and remember that.
        self._plain_config = self._make_config("off")

    def _make_config(self, thinking: str) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            max_output_tokens=self.max_tokens,
            thinking_config=(None if thinking == "off"
                             else types.ThinkingConfig(thinking_level=thinking.upper())),
            tools=_tool_declarations(),
            # Tool calls are dispatched by hand in `stream()` so they run through
            # `app.tasks`; the SDK's own calling loop would bypass the registry.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

    async def stream(self, messages: list[Message]) -> AsyncIterator[str]:
        contents = [
            types.Content(role=_ROLE.get(m["role"], "user"),
                          parts=[types.Part.from_text(text=m["content"])])
            for m in messages
        ]
        produced = False
        finish = None
        # Each pass streams one model turn. If that turn asked for tools we run
        # them, append the results and go round again; otherwise we are done.
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            calls: list[types.FunctionCall] = []
            turn_parts: list[types.Part] = []
            produced = False
            finish = None
            try:
                async for chunk in self._chunks(contents):
                    for part in _visible_parts(chunk):
                        if part.function_call is not None:
                            calls.append(part.function_call)
                            turn_parts.append(part)
                        elif part.text:
                            produced = True
                            turn_parts.append(part)
                            yield part.text
                    if chunk.candidates and chunk.candidates[0].finish_reason:
                        finish = chunk.candidates[0].finish_reason
                    if chunk.prompt_feedback and chunk.prompt_feedback.block_reason:
                        finish = chunk.prompt_feedback.block_reason
            except genai.errors.ServerError as exc:
                if exc.code != 503:
                    raise RuntimeError(_scrub(str(exc))) from None
                # Out of retries. Answer rather than fail: `assistant.py` drops
                # the user's turn from history when `stream()` raises, and a
                # busy model is no reason to forget what was said.
                log.warning("Gemini still overloaded after %d retries; telling the user",
                            MAX_503_RETRIES)
                if not produced:
                    yield OVERLOADED_REPLY
                return
            except Exception as exc:  # noqa: BLE001 - re-raise without leaking secrets
                raise RuntimeError(_scrub(str(exc))) from None

            if not calls:
                break
            if round_no == MAX_TOOL_ROUNDS:
                log.warning("Tool loop still calling after %d rounds; stopping", MAX_TOOL_ROUNDS)
                if not produced:
                    yield "Sorry, I got stuck working that one out."
                    produced = True
                break

            contents.append(types.Content(role="model", parts=turn_parts))
            results = [
                types.Part.from_function_response(
                    name=call.name, response=await tasks.run(call.name, dict(call.args or {})))
                for call in calls
            ]
            contents.append(types.Content(role="user", parts=results))

        if finish is not None and str(finish).endswith(("SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT")):
            log.warning("Gemini blocked the reply: %s", finish)
            if not produced:
                yield "I can't help with that one."
        elif str(finish).endswith("MAX_TOKENS"):
            log.warning("Reply truncated at max_output_tokens=%d", self.max_tokens)

    async def _chunks(self, contents: list[types.Content]):
        """Stream raw chunks; the SDK surfaces request errors on the first one.

        Two failures earn another request instead of an error: a 503, retried
        up to `MAX_503_RETRIES` times with an exponential backoff, and the
        one-off 400 about the thinking level, which drops this brain to the
        model's default and tries once more.

        Both paths are finite - the 503 count is capped, and the thinking
        fallback can only fire while `_config` is not already `_plain_config`
        - so this loop always terminates. An attempt that already yielded a
        chunk is never retried: that would repeat text the user has heard.
        """
        retries = 0
        while True:
            started = False
            try:
                async for chunk in await self._client.aio.models.generate_content_stream(
                        model=self.model, contents=contents, config=self._config):
                    started = True
                    yield chunk
                return
            except genai.errors.ServerError as exc:
                if started or exc.code != 503 or retries >= MAX_503_RETRIES:
                    raise
                delay = _backoff(retries)
                retries += 1
                log.warning("Gemini is overloaded (503); retry %d of %d in %.1fs",
                            retries, MAX_503_RETRIES, delay)
                await asyncio.sleep(delay)
            except genai.errors.ClientError as exc:
                retry = (not started and exc.code == 400 and "thinking" in str(exc).lower()
                         and self._config is not self._plain_config)
                if not retry:
                    raise
                log.warning("%s rejected the thinking level; using the model default from now on", self.model)
                self._config = self._plain_config


def _backoff(retry: int) -> float:
    """Exponential delay with equal jitter, so retries never march in step."""
    ceiling = min(RETRY_CAP_S, RETRY_BASE_S * 2 ** retry)
    return ceiling / 2 + random.uniform(0, ceiling / 2)


def _tool_declarations() -> list[types.Tool] | None:
    """Everything registered in `app.tasks`, in Gemini's shape."""
    registered = tasks.all_tools()
    if not registered:
        return None
    return [types.Tool(function_declarations=[
        types.FunctionDeclaration(name=t.name, description=t.description, parameters=t.parameters)
        for t in registered
    ])]


def _visible_parts(chunk) -> list[types.Part]:
    """Parts of a streamed chunk, minus the model's private thinking."""
    if not chunk.candidates:
        return []
    content = chunk.candidates[0].content
    if content is None or not content.parts:
        return []
    return [p for p in content.parts if not getattr(p, "thought", False)]


def has_credentials() -> bool:
    """True if the SDK will be able to authenticate without asking."""
    return any(os.environ.get(v) for v in KEY_VARS)


def _scrub(text: str) -> str:
    """Make sure an error surfaced to the client can never contain the key."""
    for var in KEY_VARS:
        key = os.environ.get(var)
        if key:
            text = text.replace(key, "***")
    return text
