"""Post-call summary: the note a sales team would want in the CRM.

Two sources, kept apart on purpose:

* Facts come from what the tools recorded during the call (was a lead saved, was
  a callback booked, did the customer opt out). The model never gets to decide
  these.
* Judgement (needs, objections, interest level, a readable summary) comes from
  one call to Sarvam's general model, `sarvam-105b`, over the transcript. It is
  not on the live audio path, so its latency does not matter.

If that model call fails, the summary still goes out with the facts alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from livekit.agents import ChatContext, llm

from prompts import SUMMARY_INSTRUCTIONS

logger = logging.getLogger("advisor.summary")


def transcript_lines(history: ChatContext, max_chars: int = 12000) -> list[str]:
    lines: list[str] = []
    for item in history.items:
        if getattr(item, "type", None) != "message" or item.role not in ("user", "assistant"):
            continue
        text = (item.text_content or "").strip()
        if text:
            lines.append(f"{'Customer' if item.role == 'user' else 'Agent'}: {text}")
    # Keep the end of very long calls: the outcome is decided there.
    while sum(len(line) for line in lines) > max_chars and len(lines) > 4:
        lines.pop(0)
    return lines


def disposition(state: Any) -> str:
    """The call outcome, from recorded facts only."""
    if state.do_not_call:
        return "do_not_call"
    if state.lead:
        return "application_started"
    if state.callback:
        return "callback_scheduled"
    if state.recommended:
        return "pitched_no_commitment"
    return "no_pitch"


_TEXT_KEYS = ("interest_level", "customer_needs", "next_step", "summary", "language")


def _parse_json(text: str) -> dict[str, Any]:
    """Read the model's notes, tolerating the almost-JSON a model sometimes writes.

    Seen on the first live call: `"customer_needs": The customer wants ...` with the
    sentence left unquoted, which strict JSON parsing rejects. JSON mode is requested
    from the API as well; this repair is the second line of defence.
    """
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in model output")
    block = text[start : end + 1]
    try:
        return json.loads(block)
    except json.JSONDecodeError:
        pass
    notes: dict[str, Any] = {}
    listed = re.search(r'"objections"\s*:\s*\[(.*?)\]', block, re.DOTALL)
    if listed:
        notes["objections"] = re.findall(r'"([^"]+)"', listed.group(1))
    for key in _TEXT_KEYS:
        found = re.search(rf'"{key}"\s*:\s*(.+)', block)
        if found:
            notes[key] = found.group(1).strip().rstrip(",").strip().strip('"')
    if not notes:
        raise ValueError("model output was not JSON and could not be repaired")
    return notes


async def build_summary(
    history: ChatContext, state: Any, model: llm.LLM | None, *, reason: str, timeout: float = 10.0
) -> dict[str, Any]:
    lines = transcript_lines(history)
    customer_turns = sum(1 for line in lines if line.startswith("Customer:"))
    summary: dict[str, Any] = {
        "disposition": disposition(state),
        "ended_by": reason,
        "recommended_card": (state.recommended or {}).get("name"),
        "lead_reference": (state.lead or {}).get("id"),
        "callback_slot": (state.callback or {}).get("slot_label"),
        "customer_turns": customer_turns,
        "statement_shared": getattr(state, "statement", None) is not None,
        "profile": dict(state.profile),
    }
    if customer_turns < 2 or model is None:
        summary["summary"] = "The call was too short to write notes."
        return summary

    facts = {k: summary[k] for k in ("disposition", "recommended_card", "lead_reference", "callback_slot")}
    ctx = ChatContext.empty()
    ctx.add_message(role="system", content=SUMMARY_INSTRUCTIONS)
    ctx.add_message(
        role="user",
        content="Facts recorded by the system:\n"
        + json.dumps(facts, ensure_ascii=False)
        + "\n\nTranscript:\n"
        + "\n".join(lines),
    )

    async def _ask() -> str:
        parts: list[str] = []
        # JSON mode: without it sarvam-105b left sentence values unquoted.
        async with model.chat(chat_ctx=ctx, extra_kwargs={"response_format": {"type": "json_object"}}) as stream:
            async for chunk in stream:
                if chunk.delta and chunk.delta.content:
                    parts.append(chunk.delta.content)
        return "".join(parts)

    try:
        notes = _parse_json(await asyncio.wait_for(_ask(), timeout=timeout))
        for key in ("interest_level", "customer_needs", "objections", "next_step", "summary", "language"):
            if key in notes:
                summary[key] = notes[key]
    except Exception as exc:
        # A model or API failure here must not lose the factual part of the record.
        logger.warning("summary model call failed (%s): %s", type(exc).__name__, exc)
        summary["summary"] = "Automatic notes were unavailable for this call; see the transcript."
        summary["notes_error"] = type(exc).__name__
    return summary
