"""`get_current_time`: the real system clock, so the model never guesses it.

A language model has no clock — left to itself it invents a plausible time.
This tool reads the host clock and converts it to the configured zone.

Env:
    NEXXA_TIMEZONE   IANA zone name (default: Asia/Kolkata)
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .registry import register

log = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "Asia/Kolkata"

# Used only if the tz database is unavailable (Windows without `tzdata`).
# Asia/Kolkata is a fixed +05:30 with no DST, so this stays correct.
_FALLBACK_OFFSETS = {"Asia/Kolkata": timedelta(hours=5, minutes=30), "UTC": timedelta(0)}


def configured_timezone() -> str:
    return os.environ.get("NEXXA_TIMEZONE") or DEFAULT_TIMEZONE


def _zone(name: str) -> tuple[dt_timezone | ZoneInfo, str]:
    """Resolve an IANA name to a tzinfo, falling back to a fixed offset."""
    try:
        return ZoneInfo(name), name
    except (ZoneInfoNotFoundError, ValueError):
        offset = _FALLBACK_OFFSETS.get(name)
        if offset is None:
            log.warning("Unknown timezone %r; using the host's local zone", name)
            return datetime.now().astimezone().tzinfo, name
        log.warning("No tz database for %r (pip install tzdata); using a fixed offset", name)
        return dt_timezone(offset), name


@register(
    "get_current_time",
    "Get the current date and time from the system clock. Call this whenever the "
    "user asks what time or what day it is, or whenever the answer depends on the "
    "current time. Never guess the time.",
    {
        "type": "object",
        "properties": {
            "timezone": {
                "type": "string",
                "description": "Optional IANA timezone name, e.g. 'Asia/Kolkata' or "
                               "'Europe/London'. Omit to use the user's configured zone.",
            },
        },
    },
)
def get_current_time(timezone: str | None = None) -> dict:  # noqa: A002 - matches the schema
    tz, name = _zone(timezone or configured_timezone())
    now = datetime.now(tz)
    return {
        # Pre-formatted for speech so the model does not have to reformat a
        # timestamp (and get it wrong).
        "spoken_time": now.strftime("%I:%M %p").lstrip("0"),
        "spoken_date": now.strftime("%A, %d %B %Y").replace(" 0", " "),
        "iso": now.isoformat(timespec="seconds"),
        "timezone": name,
        "utc_offset": now.strftime("%z"),
    }
