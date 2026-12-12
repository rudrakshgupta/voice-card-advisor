"""One-way event channel from the agent to the browser.

The audio and the transcript travel on LiveKit's own tracks and text streams.
Everything else the page shows (customer profile, recommended card, captured
lead, tool activity, per-turn latency, errors) is sent as small JSON messages on
a LiveKit text stream with the topic below.

Sending is fire-and-forget: a UI update must never delay or break the call.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

from livekit import rtc

logger = logging.getLogger("advisor.ui")

UI_TOPIC = "advisor.ui"

_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9](?:[\s-]?\d){9}(?!\d)")


def redact(text: str) -> str:
    """Mask anything that looks like an Indian mobile number before it leaves the agent."""
    return _PHONE.sub(lambda m: "••••••" + re.sub(r"\D", "", m.group())[-4:], text)


class UiChannel:
    def __init__(self, room: rtc.Room) -> None:
        self._room = room
        self._tasks: set[asyncio.Task[None]] = set()

    def emit(self, event_type: str, **data: Any) -> None:
        payload = json.dumps({"type": event_type, "ts": time.time(), **data}, ensure_ascii=False)
        task = asyncio.create_task(self._send(payload))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send(self, payload: str) -> None:
        try:
            await self._room.local_participant.send_text(payload, topic=UI_TOPIC)
        except Exception as exc:  # console mode has no browser; a dropped UI event is not fatal
            logger.debug("ui event not delivered: %s", exc)

    async def flush(self) -> None:
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
