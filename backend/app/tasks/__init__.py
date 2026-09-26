"""Task / tool execution: runs actions the brain requests.

Tools register here via a common interface so new capabilities can be added
as plugins without touching the brain or core.

Public surface:
    Tool, register, all_tools, get, run

To add a tool: write a module in this package, decorate the function with
`@register(...)`, and import it below so the decorator runs at startup.
"""

from __future__ import annotations

from .registry import NO_ARGS, Tool, all_tools, get, register, run

# Importing a tool module is what registers it.
from . import clock, desktop  # noqa: E402,F401  (import for side effect)

__all__ = ["Tool", "NO_ARGS", "register", "all_tools", "get", "run"]
