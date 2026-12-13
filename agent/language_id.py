"""Ask Sarvam which language a piece of text is in.

Used for one case only: a transcript in Roman letters that does not read as English.

Sarvam's live speech-to-text settles on one language per stream. Once it has decided a call
is in English, Hindi or Tamil speech comes back as English "written in Roman letters":
"Mujhe fuel ke liye ek credit card chahiye", "Enakku travel-ku oru credit card vendum".
In the checks run on 13 December 2026 this happened even to a call that opened in Tamil.
People also type that way. Sarvam's language-identification endpoint names the language of
such text correctly, so the harness asks it, answers in that language, and pins the live
speech-to-text to it for the rest of the call (see agent.py).
"""

from __future__ import annotations

import asyncio
import logging
import os

import aiohttp

logger = logging.getLogger("advisor.language")

URL = "https://api.sarvam.ai/text-lid"
# The reply waits for this call, so it is given little time. No answer means no change of language.
TIMEOUT_SECONDS = float(os.getenv("LANGUAGE_ID_TIMEOUT", "1.5"))

_session: aiohttp.ClientSession | None = None


async def identify(text: str) -> str | None:
    """A code such as 'hi-IN', 'ta-IN' or 'en-IN', or None if there was no usable answer."""
    global _session
    key = os.getenv("SARVAM_API_KEY")
    if not key or not text.strip():
        return None
    try:
        if _session is None or _session.closed:
            _session = aiohttp.ClientSession()  # kept open: later calls skip the TLS handshake
        async with _session.post(
            URL,
            json={"input": text[:500]},
            headers={"api-subscription-key": key},
            timeout=aiohttp.ClientTimeout(total=TIMEOUT_SECONDS),
        ) as response:
            if response.status != 200:
                logger.warning("language identification answered %s", response.status)
                return None
            return (await response.json()).get("language_code") or None
    except (asyncio.TimeoutError, aiohttp.ClientError) as exc:
        logger.warning("language identification failed: %s", type(exc).__name__)
        return None


async def aclose() -> None:
    global _session
    if _session is not None and not _session.closed:
        await _session.close()
    _session = None
