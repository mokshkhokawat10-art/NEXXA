"""Tool registry: the provider-agnostic side of function calling.

A tool is a name, a description, a JSON-Schema description of its arguments
and something to call. Brains translate `all_tools()` into whatever shape
their provider wants and hand results back through `run()`.

Nothing here knows about Gemini, Claude or the WebSocket layer, so a tool
written once works for whichever brain is configured.
"""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger(__name__)

#: An arguments schema taking nothing.
NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    #: JSON Schema for the arguments object.
    parameters: dict[str, Any] = field(default_factory=lambda: dict(NO_ARGS))
    fn: Callable[..., Any] = field(default=lambda: None)


_REGISTRY: dict[str, Tool] = {}


def register(name: str, description: str, parameters: dict[str, Any] | None = None):
    """Decorator registering `fn` as the tool `name`.

    The function may be sync or async; `run()` handles both.
    """
    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        if name in _REGISTRY:
            raise ValueError(f"Tool {name!r} is already registered")
        _REGISTRY[name] = Tool(name, description, parameters or dict(NO_ARGS), fn)
        return fn
    return decorate


def all_tools() -> list[Tool]:
    return list(_REGISTRY.values())


def get(name: str) -> Tool | None:
    return _REGISTRY.get(name)


async def run(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute a tool and return a JSON-serialisable result.

    Never raises: a bad name or a failing tool comes back as `{"error": ...}`
    so the brain can tell the model what went wrong instead of the whole turn
    collapsing.
    """
    tool = _REGISTRY.get(name)
    if tool is None:
        log.warning("Model asked for unknown tool %r", name)
        return {"error": f"unknown tool: {name}"}
    try:
        result = tool.fn(**(args or {}))
        if inspect.isawaitable(result):
            result = await result
    except Exception as exc:  # noqa: BLE001 - reported to the model, not raised
        log.exception("Tool %s failed", name)
        return {"error": f"{type(exc).__name__}: {exc}"}
    log.info("Tool %s(%s) -> %s", name, args or {}, result)
    return result if isinstance(result, dict) else {"result": result}
