"""Brain interface.

A brain turns a conversation (list of role/content messages) into a streamed
assistant reply. The provider behind it is swappable: implement `stream()`
and register the class in `create_brain()`.

Message format is the plain `{"role": "user"|"assistant", "content": str}`
shape so that history can be stored/serialised without provider types.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncIterator, TypedDict


class Message(TypedDict):
    role: str       # "user" | "assistant"
    content: str


class Brain(ABC):
    """Async interface. `stream()` yields text chunks as they are produced."""

    #: Human-readable identifier, surfaced to the frontend and logs.
    name: str = "brain"

    @abstractmethod
    def stream(self, messages: list[Message]) -> AsyncIterator[str]:
        """Yield the assistant reply for `messages` as incremental text.

        `messages` is the full conversation so far, oldest first, ending with
        the user turn to answer. Implementations must not mutate it.
        """
